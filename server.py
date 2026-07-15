"""ia_optimizer_mcp — MCP server for the IA Optimization Engine.

Exposes four tools the Claude Fable 5 system prompt expects:
  crawl_site, fetch_page, accessibility_scan, rag_query

Stack: FastMCP (official MCP Python SDK), Pydantic v2, httpx.
Transport: stdio for local use / Claude Desktop; swap to streamable
HTTP when deploying behind the mcp.duxresearch.com Caddy gateway.

Implementation notes are inline as TODOs — this file is the contract
(schemas, annotations, error shapes). Wire in your actual crawler,
axe-core runner, and Qdrant client behind these signatures.
"""

import json
import os
import re
from enum import Enum
from typing import Optional
from urllib.parse import urljoin, urlparse

import httpx
from axe_playwright_python import AxeBuilder
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, ConfigDict, Field, HttpUrl
from playwright.async_api import async_playwright
from qdrant_client import QdrantClient
from qdrant_client.models import Distance
from selectolax.parser import HTMLParser
from sentence_transformers import SentenceTransformer

mcp = FastMCP("ia_optimizer_mcp")

SCRAPINGBEE_API_KEY = os.getenv("SCRAPINGBEE_API_KEY")
PAGESPEED_API_KEY = os.getenv("PAGESPEED_API_KEY")
QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY")
EMBEDDING_MODEL_NAME = os.getenv("EMBEDDING_MODEL_NAME", "sentence-transformers/all-MiniLM-L6-v2")
QDRANT_SCORE_THRESHOLD = float(os.getenv("QDRANT_SCORE_THRESHOLD", "0.35"))
SCRAPINGBEE_ENDPOINT = "https://app.scrapingbee.com/api/v1"
PAGESPEED_ENDPOINT = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"

BOOKING_CTA_REGEX = re.compile(r"\b(book|reserve|check availability|availability|select room|book now|reserve now)\b", re.I)


# ---------------------------------------------------------------------------
# Shared config
# ---------------------------------------------------------------------------

class StrictModel(BaseModel):
    model_config = ConfigDict(
        str_strip_whitespace=True,
        validate_assignment=True,
        extra="forbid",
    )


def _err(tool: str, message: str, hint: str) -> str:
    """Uniform, actionable error shape — the agent reads `hint` to self-correct."""
    return json.dumps({"tool": tool, "error": message, "hint": hint})


# ---------------------------------------------------------------------------
# 1. crawl_site
# ---------------------------------------------------------------------------

class CrawlSiteInput(StrictModel):
    """Input for crawl_site."""

    url: HttpUrl = Field(
        ...,
        description="Root URL to crawl (e.g., 'https://therenwick.com'). Must include schema.",
    )
    max_depth: int = Field(
        default=3,
        description="Maximum link depth from the root. Hospitality sites rarely need more than 3.",
        ge=1,
        le=5,
    )
    max_pages: int = Field(
        default=100,
        description="Hard cap on pages crawled, to bound cost and context size.",
        ge=1,
        le=500,
    )


@mcp.tool(
    name="crawl_site",
    annotations={
        "title": "Crawl Site Structure",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
async def crawl_site(params: CrawlSiteInput) -> str:
    """Crawl a website and return its information architecture.

    Respects robots.txt. Returns a JSON site map: every discovered URL with
    title, meta description, H1/H2 heading structure, depth from root,
    inbound/outbound internal link counts, HTTP status, and canonical URL.
    Also returns aggregate stats (page count, max depth, orphan pages,
    redirect chains, broken links).

    Returns:
        str: JSON — {
            "root": str,
            "stats": {"pages": int, "max_depth": int, "orphans": [str],
                       "broken_links": [{"from": str, "to": str, "status": int}]},
            "pages": [{"url": str, "title": str, "meta_description": str,
                        "h1": str, "h2": [str], "depth": int, "status": int,
                        "canonical": str, "inlinks": int, "outlinks": int}]
        }
    """
    # For now, crawl_site is intentionally left as a higher-level tool contract.
    # The primary wired signals for the audit are fetch_page, accessibility_scan,
    # and page-speed insights. Implementing a full BFS crawler is next.
    return _err(
        "crawl_site",
        "Not implemented",
        "Wire the crawler with ScrapingBee and selectolax; fetch_page and accessibility_scan are available.",
    )


# ---------------------------------------------------------------------------
# 2. fetch_page
# ---------------------------------------------------------------------------

class FetchPageInput(StrictModel):
    """Input for fetch_page."""

    url: HttpUrl = Field(
        ...,
        description="Single page URL to fetch and parse in depth.",
    )
    include_html: bool = Field(
        default=False,
        description="If true, include raw HTML (truncated to 50KB). Default returns parsed/extracted content only, which is cheaper on context.",
    )


@mcp.tool(
    name="fetch_page",
    annotations={
        "title": "Fetch and Parse Single Page",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
async def _fetch_with_scrapingbee(url: str, render_js: bool = True) -> str:
    if not SCRAPINGBEE_API_KEY:
        raise ValueError("SCRAPINGBEE_API_KEY is required to use ScrapingBee.")

    async with httpx.AsyncClient(timeout=30) as client:
        params = {
            "api_key": SCRAPINGBEE_API_KEY,
            "url": url,
            "render_js": "true" if render_js else "false",
            "wait": 2000,
            "extract_rules": json.dumps({}),
        }
        response = await client.get(SCRAPINGBEE_ENDPOINT, params=params)
        response.raise_for_status()
        return response.text

async def _fetch_page_speed(url: str, strategy: str = "mobile") -> Optional[dict]:
    if not PAGESPEED_API_KEY:
        return None

    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(
            PAGESPEED_ENDPOINT,
            params={"url": url, "strategy": strategy, "key": PAGESPEED_API_KEY},
        )
        response.raise_for_status()
        payload = response.json()

    lighthouse = payload.get("lighthouseResult", {})
    categories = lighthouse.get("categories", {})
    audits = lighthouse.get("audits", {})
    return {
        "performance": categories.get("performance", {}).get("score"),
        "accessibility": categories.get("accessibility", {}).get("score"),
        "seo": categories.get("seo", {}).get("score"),
        "best_practices": categories.get("best-practices", {}).get("score"),
        "first_contentful_paint": audits.get("first-contentful-paint", {}).get("displayValue"),
        "largest_contentful_paint": audits.get("largest-contentful-paint", {}).get("displayValue"),
        "cumulative_layout_shift": audits.get("cumulative-layout-shift", {}).get("displayValue"),
        "time_to_first_byte": audits.get("server-response-time", {}).get("displayValue"),
    }

async def _parse_page_html(url: str, html: str) -> dict:
    tree = HTMLParser(html)
    heading_nodes = tree.css("h1, h2, h3, h4, h5, h6")
    headings = []
    for node in heading_nodes:
        level = int(node.tag[1]) if node.tag and node.tag.startswith("h") else 0
        text = node.text(strip=True)
        if text:
            headings.append({"level": level, "text": text})

    title = (tree.css_first("title").text(strip=True) or "").strip()
    lang = tree.css_first("html").attributes.get("lang", "") if tree.css_first("html") else ""
    meta = {
        "description": (tree.css_first("meta[name=description]") or tree.css_first("meta[name='description']")).attributes.get("content", "") if tree.css_first("meta[name=description]") else "",
        "og": {},
        "robots": (tree.css_first("meta[name=robots]") or tree.css_first("meta[name='robots']")).attributes.get("content", "") if tree.css_first("meta[name=robots]") else "",
    }
    for og_tag in tree.css("meta[property^='og:']"):
        key = og_tag.attributes.get("property", "")
        if key:
            meta["og"][key] = og_tag.attributes.get("content", "")

    structured_data = []
    for script in tree.css("script[type='application/ld+json']"):
        raw = script.text(strip=True)
        if raw:
            try:
                structured_data.append(json.loads(raw))
            except json.JSONDecodeError:
                continue

    ctas = []
    for anchor in tree.css("a[href]"):
        text = anchor.text(strip=True)
        href = anchor.attributes.get("href", "")
        if text and BOOKING_CTA_REGEX.search(text):
            ctas.append({"text": text, "href": urljoin(url, href)})

    images = tree.css("img")
    total_images = len(images)
    images_with_alt = sum(1 for img in images if img.attributes.get("alt", "").strip())
    alt_text_coverage = round(images_with_alt / total_images, 2) if total_images else 1.0

    body_text = " ".join([node.text(strip=True) for node in tree.css("body *") if node.tag in {"p", "li", "span", "div", "h1", "h2", "h3", "h4"}])
    text_excerpt = body_text[:2000]

    return {
        "url": url,
        "title": title,
        "lang": lang,
        "headings": headings,
        "meta": meta,
        "structured_data": structured_data,
        "ctas": ctas,
        "alt_text_coverage": alt_text_coverage,
        "text_excerpt": text_excerpt,
    }

async def fetch_page(params: FetchPageInput) -> str:
    """Fetch one page for close inspection.

    Extracts: visible text content, full heading outline, meta tags,
    schema.org structured data (JSON-LD blocks parsed and returned as
    objects), CTA links (anchor text + href for booking/reservation
    patterns), image alt-text coverage ratio, and hreflang/lang signals.

    Use this after crawl_site to zoom into money pages (homepage,
    booking flow, rate pages) — not as a substitute for crawling.

    Returns:
        str: JSON — {
            "url": str, "title": str, "lang": str,
            "headings": [{"level": int, "text": str}],
            "meta": {"description": str, "og": {...}, "robots": str},
            "structured_data": [dict],       # parsed JSON-LD blocks
            "ctas": [{"text": str, "href": str}],
            "alt_text_coverage": float,       # 0.0–1.0
            "text_excerpt": str,              # first ~2000 chars of body text
            "html": str | null                # only if include_html=true
        }
    """
    try:
        html = await _fetch_with_scrapingbee(str(params.url), render_js=True)
    except Exception as exc:
        return _err(
            "fetch_page",
            f"Failed fetching page with ScrapingBee: {exc}",
            "Check SCRAPINGBEE_API_KEY and page accessibility.",
        )

    parsed = await _parse_page_html(str(params.url), html)
    page_speed = await _fetch_page_speed(str(params.url))

    data = {
        **parsed,
        "html": html[:50000] if params.include_html else None,
    }
    if page_speed is not None:
        data["page_speed"] = page_speed

    return json.dumps(data)


# ---------------------------------------------------------------------------
# Qdrant / embedding helpers
# ---------------------------------------------------------------------------

_embedding_model = None

def _get_embedding_model() -> SentenceTransformer:
    global _embedding_model
    if _embedding_model is None:
        _embedding_model = SentenceTransformer(EMBEDDING_MODEL_NAME)
    return _embedding_model


def _embed_text(text: str) -> list[float]:
    model = _get_embedding_model()
    embedding = model.encode(text, convert_to_numpy=True, normalize_embeddings=True)
    return embedding.tolist()


def _get_qdrant_client() -> QdrantClient:
    kwargs = {"url": QDRANT_URL}
    if QDRANT_API_KEY:
        kwargs["api_key"] = QDRANT_API_KEY
    return QdrantClient(**kwargs)


# ---------------------------------------------------------------------------
# 3. accessibility_scan
# ---------------------------------------------------------------------------

class WcagLevel(str, Enum):
    A = "A"
    AA = "AA"
    AAA = "AAA"


class AccessibilityScanInput(StrictModel):
    """Input for accessibility_scan."""

    url: HttpUrl = Field(
        ...,
        description="Page URL to scan for WCAG violations.",
    )
    level: WcagLevel = Field(
        default=WcagLevel.AA,
        description="WCAG conformance level to test against. AA is the standard commercial target.",
    )


@mcp.tool(
    name="accessibility_scan",
    annotations={
        "title": "WCAG Accessibility Scan",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
async def accessibility_scan(params: AccessibilityScanInput) -> str:
    """Run an automated WCAG scan on a single page.

    Backed by axe-core (via Playwright headless render, so JS-heavy pages
    are evaluated post-render). Returns violations grouped by impact with
    the affected selector, a plain-language description, and a remediation
    hint per issue. Automated scanning covers roughly 30-40% of WCAG
    criteria — the brief should note this limitation.

    Returns:
        str: JSON — {
            "url": str, "level": str,
            "summary": {"critical": int, "serious": int, "moderate": int, "minor": int},
            "violations": [{"id": str, "impact": str, "description": str,
                             "help": str, "selector": str, "wcag_refs": [str]}]
        }
    """
    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            page = await browser.new_page()
            await page.goto(str(params.url), wait_until="networkidle", timeout=45000)
            axe = AxeBuilder(page)
            results = await axe.analyze()
            await browser.close()
    except Exception as exc:
        return _err(
            "accessibility_scan",
            f"Accessibility scanning failed: {exc}",
            "Verify Playwright and axe-playwright-python are installed and that the target page is reachable.",
        )

    violations = []
    for violation in results.get("violations", []):
        selector = ""
        nodes = violation.get("nodes", [])
        if nodes:
            selector = nodes[0].get("target", [""])[0] if nodes[0].get("target") else ""
        wcag_refs = [ref.get("value", "") for ref in violation.get("wcag", [])] if violation.get("wcag") else []
        violations.append(
            {
                "id": violation.get("id", ""),
                "impact": violation.get("impact", "unknown"),
                "description": violation.get("description", ""),
                "help": violation.get("help", ""),
                "selector": selector,
                "wcag_refs": wcag_refs,
            }
        )

    summary = {
        "critical": sum(1 for v in violations if v["impact"] == "critical"),
        "serious": sum(1 for v in violations if v["impact"] == "serious"),
        "moderate": sum(1 for v in violations if v["impact"] == "moderate"),
        "minor": sum(1 for v in violations if v["impact"] == "minor"),
    }

    return json.dumps(
        {
            "url": str(params.url),
            "level": params.level.value,
            "summary": summary,
            "violations": violations,
        }
    )


# ---------------------------------------------------------------------------
# 4. rag_query
# ---------------------------------------------------------------------------

class RagCollection(str, Enum):
    UX_BENCHMARKS = "ux_benchmarks"
    ANALYTICS = "analytics_findings"
    HOSPITALITY_PATTERNS = "hospitality_patterns"


class RagQueryInput(StrictModel):
    """Input for rag_query."""

    query: str = Field(
        ...,
        description="One specific question per call (e.g., 'hotel booking funnel step count benchmarks'). Do not batch multiple topics into one query.",
        min_length=3,
        max_length=300,
    )
    collection: RagCollection = Field(
        default=RagCollection.UX_BENCHMARKS,
        description="Which knowledge collection to search.",
    )
    top_k: int = Field(
        default=5,
        description="Number of chunks to return.",
        ge=1,
        le=10,
    )


@mcp.tool(
    name="rag_query",
    annotations={
        "title": "Query UX/Analytics Knowledge Base",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def rag_query(params: RagQueryInput) -> str:
    """Search the proprietary UX best-practices and analytics knowledge base.

    Semantic retrieval from Qdrant. Returns the top matching chunks with
    their source labels so the agent can cite specific evidence.

    Returns:
        str: JSON — {
            "query": str, "collection": str,
            "results": [{"text": str, "source": str, "score": float}],
            "no_results": bool
        }
    """
    try:
        client = _get_qdrant_client()
        query_vector = _embed_text(params.query)
        search_results = client.search(
            collection_name=params.collection.value,
            query_vector=query_vector,
            limit=params.top_k,
            with_payload=["text", "source"],
        )
    except Exception as exc:
        return _err(
            "rag_query",
            f"Qdrant search failed: {exc}",
            "Verify QDRANT_URL, QDRANT_API_KEY, collection names, and that the collection contains embedded points.",
        )

    results = []
    for hit in search_results:
        score = hit.score if hit.score is not None else 0.0
        if score < QDRANT_SCORE_THRESHOLD:
            continue
        payload = hit.payload or {}
        results.append(
            {
                "text": payload.get("text", ""),
                "source": payload.get("source", ""),
                "score": score,
            }
        )

    return json.dumps(
        {
            "query": params.query,
            "collection": params.collection.value,
            "results": results,
            "no_results": len(results) == 0,
        }
    )


if __name__ == "__main__":
    mcp.run()
