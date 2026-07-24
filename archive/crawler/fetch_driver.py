"""Pluggable fetch driver with an escalation ladder (Task 3).

Local Playwright is the default (0 credits). ScrapingBee is a fallback,
never the default — most hotel content pages render server-side, so basic
(render_js=False, 1 credit) is tried before js (render_js=True, 5 credits).
scrapingbee_premium is intentionally NOT part of the automatic ladder: it's
opt-in only, for geo-variant mode (see fetch_premium).
"""
from __future__ import annotations

import asyncio
import os
import re
import time
from dataclasses import dataclass
from typing import Optional

import httpx
from playwright.async_api import Browser, TimeoutError as PlaywrightTimeoutError, async_playwright

SCRAPINGBEE_ENDPOINT = "https://app.scrapingbee.com/api/v1"

CHALLENGE_MARKERS = (
    "attention required",
    "checking your browser",
    "captcha",
    "access denied",
    "cf-browser-verification",
)
EMPTY_SHELL_WORD_THRESHOLD = 40
TAG_STRIP_RE = re.compile(r"<[^>]+>")


@dataclass
class FetchResult:
    url: str
    final_url: str
    html: str
    status: int
    driver: str
    credits_used: float
    fetch_ms: float


def _looks_like_challenge(html: str) -> bool:
    lowered = html.lower()
    return any(marker in lowered for marker in CHALLENGE_MARKERS)


def _looks_like_empty_shell(html: str) -> bool:
    text = TAG_STRIP_RE.sub(" ", html)
    return len(text.split()) < EMPTY_SHELL_WORD_THRESHOLD


class FetchDriver:
    """Owns one Playwright browser for the lifetime of a crawl.

    Escalation: local -> (429) local_backoff -> (403/challenge, no key required
    to *try* local first) scrapingbee_basic -> (empty content shell)
    scrapingbee_js. Use as an async context manager.
    """

    def __init__(self, scrapingbee_api_key: Optional[str] = None, timeout_ms: int = 20000, settle_ms: int = 3000):
        self.scrapingbee_api_key = scrapingbee_api_key or os.getenv("SCRAPINGBEE_API_KEY")
        self.timeout_ms = timeout_ms
        self.settle_ms = settle_ms
        self._playwright = None
        self._browser: Optional[Browser] = None
        self.cost_trail: dict[str, dict[str, float]] = {}

    async def __aenter__(self) -> "FetchDriver":
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=True)
        return self

    async def __aexit__(self, *exc) -> None:
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()

    def _log_cost(self, driver: str, credits: float) -> None:
        entry = self.cost_trail.setdefault(driver, {"requests": 0, "credits_used": 0.0})
        entry["requests"] += 1
        entry["credits_used"] += credits

    async def fetch(self, url: str) -> FetchResult:
        local_result = await self._fetch_local(url)

        needs_escalation = (
            local_result is None
            or local_result.status == 403
            or _looks_like_challenge(local_result.html)
        )
        if not needs_escalation:
            return local_result

        if not self.scrapingbee_api_key:
            if local_result is not None:
                return local_result
            raise RuntimeError(f"local fetch failed for {url} and no SCRAPINGBEE_API_KEY is configured")

        basic = await self._fetch_scrapingbee(url, render_js=False)
        # Only escalate to the 5-credit render_js path on a genuine empty shell.
        # A ScrapingBee error (bad key, out of credits, upstream 5xx) also yields a
        # short body — escalating there would just burn 5 more credits for the same
        # error, so a non-2xx from ScrapingBee short-circuits instead of escalating.
        if basic.status >= 400 or not _looks_like_empty_shell(basic.html):
            return basic
        return await self._fetch_scrapingbee(url, render_js=True)

    async def _goto(self, page, url: str):
        """Navigate, then best-effort settle for client-side hydration.

        `domcontentloaded` is the hard gate (bounded, reliable — unlike
        `networkidle`, which never fires on analytics/chat/polling-heavy
        marketing sites and would time out a page that actually rendered).
        We then wait for `networkidle` as a *best effort* with a short budget
        so SPA content has a beat to hydrate; if it never idles we proceed
        with whatever rendered rather than failing the whole fetch.
        """
        response = await page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
        try:
            await page.wait_for_load_state("networkidle", timeout=self.settle_ms)
        except PlaywrightTimeoutError:
            pass
        return response

    async def _fetch_local(self, url: str) -> Optional[FetchResult]:
        page = await self._browser.new_page()
        start = time.monotonic()
        driver = "local"
        try:
            response = await self._goto(page, url)
            status = response.status if response else 0
            if status == 429:
                await asyncio.sleep(2)
                response = await self._goto(page, url)
                status = response.status if response else 0
                driver = "local_backoff"
            html = await page.content()
            fetch_ms = (time.monotonic() - start) * 1000
            self._log_cost(driver, 0)
            return FetchResult(
                url=url, final_url=page.url, html=html, status=status,
                driver=driver, credits_used=0, fetch_ms=fetch_ms,
            )
        except PlaywrightTimeoutError:
            return None
        finally:
            await page.close()

    async def _fetch_scrapingbee(self, url: str, render_js: bool) -> FetchResult:
        driver = "scrapingbee_js" if render_js else "scrapingbee_basic"
        start = time.monotonic()
        async with httpx.AsyncClient(timeout=45) as client:
            params = {
                "api_key": self.scrapingbee_api_key,
                "url": url,
                "render_js": "true" if render_js else "false",
            }
            response = await client.get(SCRAPINGBEE_ENDPOINT, params=params)
            fetch_ms = (time.monotonic() - start) * 1000
        # ScrapingBee doesn't bill failed requests, so only count credits on a 2xx.
        credits = (5 if render_js else 1) if response.status_code < 400 else 0
        self._log_cost(driver, credits)
        return FetchResult(
            url=url, final_url=str(response.url), html=response.text, status=response.status_code,
            driver=driver, credits_used=credits, fetch_ms=fetch_ms,
        )

    async def fetch_premium(self, url: str, country_code: str) -> FetchResult:
        """Opt-in only — geo-variant mode. Never auto-selected by fetch()."""
        if not self.scrapingbee_api_key:
            raise RuntimeError("fetch_premium requires SCRAPINGBEE_API_KEY")
        driver = "scrapingbee_premium"
        credits = 25
        start = time.monotonic()
        async with httpx.AsyncClient(timeout=45) as client:
            params = {
                "api_key": self.scrapingbee_api_key,
                "url": url,
                "render_js": "true",
                "premium_proxy": "true",
                "country_code": country_code,
            }
            response = await client.get(SCRAPINGBEE_ENDPOINT, params=params)
            fetch_ms = (time.monotonic() - start) * 1000
        self._log_cost(driver, credits)
        return FetchResult(
            url=url, final_url=str(response.url), html=response.text, status=response.status_code,
            driver=driver, credits_used=credits, fetch_ms=fetch_ms,
        )
