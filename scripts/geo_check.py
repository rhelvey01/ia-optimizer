#!/usr/bin/env python3
"""Deterministic GEO / AI-readiness check for the audit's structured-data lens.

Checks, on a sample of live URLs:
  - llms.txt / ai.txt presence
  - AI-crawler directives in robots.txt (GPTBot, ClaudeBot, Google-Extended, ...)
  - JSON-LD schema.org @types per page, plus Open Graph / Twitter card presence

Usage:
    python3 scripts/geo_check.py URL [URL ...]
    python3 scripts/geo_check.py --json URL [URL ...]     # machine-readable

Emits a compact summary to stdout; the audit skill folds it into the GEO lens.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

AI_BOTS = ["GPTBot", "ClaudeBot", "Google-Extended", "PerplexityBot", "CCBot", "anthropic-ai", "Bytespider"]


def check_site_files(base: str) -> dict:
    out = {"llms_txt": False, "ai_txt": False, "robots_ai_rules": []}
    for path, key in [("/llms.txt", "llms_txt"), ("/ai.txt", "ai_txt"), ("/.well-known/llms.txt", "llms_txt")]:
        try:
            if httpx.get(base + path, timeout=15, follow_redirects=True).status_code == 200:
                out[key] = True
        except httpx.HTTPError:
            pass
    try:
        r = httpx.get(base + "/robots.txt", timeout=15, follow_redirects=True)
        if r.status_code == 200:
            out["robots_ai_rules"] = [b for b in AI_BOTS if b.lower() in r.text.lower()]
    except httpx.HTTPError:
        pass
    return out


def _ld_types(data, acc: list) -> None:
    if isinstance(data, list):
        for d in data:
            _ld_types(d, acc)
    elif isinstance(data, dict):
        t = data.get("@type")
        if isinstance(t, str):
            acc.append(t)
        elif isinstance(t, list):
            acc.extend(x for x in t if isinstance(x, str))
        if "@graph" in data:
            _ld_types(data["@graph"], acc)


def check_page(url: str) -> dict:
    """Render with Playwright (schema often injected client-side), extract signals."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=25000)
        time.sleep(1)
        html = page.content()
        browser.close()
    soup = BeautifulSoup(html, "html.parser")
    types: list[str] = []
    for s in soup.select("script[type='application/ld+json']"):
        try:
            _ld_types(json.loads(s.get_text(strip=True)), types)
        except Exception:
            pass
    return {
        "url": url,
        "json_ld_types": sorted(set(types)),
        "open_graph": bool(soup.select("meta[property^='og:']")),
        "twitter_card": bool(soup.select("meta[name^='twitter:']")),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("urls", nargs="+")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    args = parser.parse_args()

    base = f"{urlparse(args.urls[0]).scheme}://{urlparse(args.urls[0]).netloc}"
    site = check_site_files(base)
    pages = [check_page(u) for u in args.urls]

    if args.json:
        print(json.dumps({"site": site, "pages": pages}, indent=2))
        return

    print(f"=== Site-level ({base}) ===")
    print(f"  llms.txt: {'present' if site['llms_txt'] else 'MISSING (404)'}")
    print(f"  ai.txt:   {'present' if site['ai_txt'] else 'absent'}")
    print(f"  robots.txt AI-crawler rules: {site['robots_ai_rules'] or 'none'}")
    print("\n=== Per-page structured data ===")
    for pg in pages:
        types = ", ".join(pg["json_ld_types"]) or "NONE"
        print(f"  {urlparse(pg['url']).path or '/':32} JSON-LD=[{types}]  OG={pg['open_graph']} TW={pg['twitter_card']}")


if __name__ == "__main__":
    main()
