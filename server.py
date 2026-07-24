"""ux_agent_mcp — MCP server for the UX Agent.

Three live-check tools the audit uses:
  page_speed          — Google PageSpeed Insights (mobile Core Web Vitals)
  accessibility_scan  — axe-core via headless Playwright (WCAG)
  rag_query           — semantic search over the Qdrant benchmark DB

Stack: FastMCP (official MCP Python SDK), Pydantic v2, httpx.
Transport: stdio for local use / Claude Desktop.

Deterministic scan work (Screaming Frog ingest, SEO/content rules, IA +
content.csv) lives in ux_agent/services and scripts/, not here — this server
is only the live network-dependent capabilities.
"""

import json
import os

import httpx
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, ConfigDict, Field, HttpUrl
from playwright.async_api import async_playwright
from axe_playwright_python.async_playwright import Axe

from ux_agent.services.accessibility import WcagLevel, normalize_level, summarize_violations
from ux_agent.utils.config import get_setting

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

mcp = FastMCP("ux_agent_mcp")

PAGESPEED_API_KEY = os.getenv("PAGESPEED_API_KEY")
PAGESPEED_ENDPOINT = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"

# Retrieval goes through mcp-rag, which owns Qdrant and does its own query
# embedding + hybrid (dense + sparse) search. This server holds no Qdrant
# credentials and loads no embedding model.
MCP_RAG_URL = os.getenv("MCP_RAG_URL", "http://localhost:8000")
MCP_RAG_API_TOKEN = os.getenv("MCP_RAG_API_TOKEN")

DEFAULT_A11Y_LEVEL = get_setting("audit.accessibility.level", default="AA", env_var="UX_AGENT_A11Y_LEVEL")

class StrictModel(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, validate_assignment=True, extra="forbid")


def _err(tool: str, message: str, hint: str) -> str:
    """Uniform, actionable error shape — the agent reads `hint` to self-correct."""
    return json.dumps({"tool": tool, "error": message, "hint": hint})


# ---------------------------------------------------------------------------
# page_speed
# ---------------------------------------------------------------------------

class PageSpeedInput(StrictModel):
    """Input for page_speed."""

    url: HttpUrl = Field(..., description="Page URL to measure.")
    strategy: str = Field(default="mobile", description="'mobile' or 'desktop'. Mobile is the ranking-relevant default.")


@mcp.tool(
    name="page_speed",
    annotations={"title": "PageSpeed / Core Web Vitals", "readOnlyHint": True, "openWorldHint": True},
)
async def page_speed(params: PageSpeedInput) -> str:
    """Measure a page with Google PageSpeed Insights (Lighthouse).

    Works keyless at low quota; set PAGESPEED_API_KEY for headroom. Returns
    category scores (0-100) and the Core Web Vitals metric values.

    Returns:
        str: JSON — {"url", "strategy", "scores": {performance, accessibility,
            seo, best_practices}, "metrics": {lcp, fcp, cls, tbt, ttfb}}
    """
    query = {"url": str(params.url), "strategy": params.strategy,
             "category": ["performance", "accessibility", "seo", "best-practices"]}
    if PAGESPEED_API_KEY:
        query["key"] = PAGESPEED_API_KEY
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            response = await client.get(PAGESPEED_ENDPOINT, params=query)
            response.raise_for_status()
            lighthouse = response.json()["lighthouseResult"]
    except Exception as exc:
        return _err("page_speed", f"PageSpeed Insights failed: {exc}",
                    "Check the URL is public; if rate-limited (429/500), retry with backoff or set PAGESPEED_API_KEY.")

    cats, audits = lighthouse.get("categories", {}), lighthouse.get("audits", {})

    def pct(cat):
        s = cats.get(cat, {}).get("score")
        return round(s * 100) if s is not None else None

    def metric(key):
        return audits.get(key, {}).get("displayValue")

    return json.dumps({
        "url": str(params.url),
        "strategy": params.strategy,
        "scores": {"performance": pct("performance"), "accessibility": pct("accessibility"),
                   "seo": pct("seo"), "best_practices": pct("best-practices")},
        "metrics": {"lcp": metric("largest-contentful-paint"), "fcp": metric("first-contentful-paint"),
                    "cls": metric("cumulative-layout-shift"), "tbt": metric("total-blocking-time"),
                    "ttfb": metric("server-response-time")},
    })


# ---------------------------------------------------------------------------
# accessibility_scan
# ---------------------------------------------------------------------------

class AccessibilityScanInput(StrictModel):
    """Input for accessibility_scan."""

    url: HttpUrl = Field(..., description="Page URL to scan for WCAG violations.")
    level: WcagLevel = Field(
        default=WcagLevel(normalize_level(DEFAULT_A11Y_LEVEL)) if isinstance(DEFAULT_A11Y_LEVEL, str) else WcagLevel.AA,
        description="WCAG conformance level to test against. AA is the standard commercial target.",
    )


@mcp.tool(
    name="accessibility_scan",
    annotations={"title": "WCAG Accessibility Scan", "readOnlyHint": True, "openWorldHint": True},
)
async def accessibility_scan(params: AccessibilityScanInput) -> str:
    """Run an automated WCAG scan on a single page.

    Backed by axe-core via a headless Playwright render, so JS-heavy pages are
    evaluated post-render. Automated scanning covers roughly 30-40% of WCAG
    criteria — flag that limitation when reporting.

    Returns:
        str: JSON — {"url", "level", "summary": {critical, serious, moderate,
            minor}, "violations": [{id, impact, description, help, selector, wcag_refs}]}
    """
    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            page = await browser.new_page()
            # domcontentloaded (not networkidle): analytics/chat/polling scripts on
            # marketing sites keep the network busy and make networkidle time out on
            # pages that actually rendered fine.
            await page.goto(str(params.url), wait_until="domcontentloaded", timeout=45000)
            results = await Axe().run(page)
            await browser.close()
    except Exception as exc:
        return _err("accessibility_scan", f"Accessibility scanning failed: {exc}",
                    "Verify Playwright + axe-playwright-python are installed and the page is reachable.")

    violations = []
    for v in results.response.get("violations", []):
        nodes = v.get("nodes", [])
        selector = nodes[0].get("target", [""])[0] if nodes and nodes[0].get("target") else ""
        violations.append({
            "id": v.get("id", ""), "impact": v.get("impact", "unknown"),
            "description": v.get("description", ""), "help": v.get("help", ""),
            "selector": selector,
            "wcag_refs": [r.get("value", "") for r in v.get("wcag", [])] if v.get("wcag") else [],
        })

    return json.dumps({
        "url": str(params.url), "level": params.level.value,
        "summary": summarize_violations(violations), "violations": violations,
    })


# ---------------------------------------------------------------------------
# rag_query
# ---------------------------------------------------------------------------

class RagQueryInput(StrictModel):
    """Input for rag_query."""

    query: str = Field(..., description="One specific question per call. Don't batch topics.",
                       min_length=3, max_length=300)
    collection: str = Field(default="ux_benchmarks", description="Qdrant collection to search.")
    top_k: int = Field(default=5, description="Number of chunks to return.", ge=1, le=10)




@mcp.tool(
    name="rag_query",
    annotations={"title": "Query UX/Analytics Knowledge Base", "readOnlyHint": True, "openWorldHint": False},
)
async def rag_query(params: RagQueryInput) -> str:
    """Semantic search over the UX benchmark knowledge base, via mcp-rag.

    Sends the question as plain text to mcp-rag's /search, which owns Qdrant and
    performs its own query embedding plus hybrid (dense + sparse BM25) retrieval.
    This server does no embedding and holds no Qdrant credentials, so the
    retrieval stack can change without touching the agent.

    Returns:
        str: JSON — {"query", "collection", "results": [{text, source, title, url, score}], "no_results"}
    """
    headers = {"Authorization": f"Bearer {MCP_RAG_API_TOKEN}"} if MCP_RAG_API_TOKEN else {}
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"{MCP_RAG_URL}/search",
                json={"collection_name": params.collection, "query": params.query, "top_k": params.top_k},
                headers=headers,
            )
            response.raise_for_status()
            hits = response.json().get("results", [])
    except httpx.HTTPStatusError as exc:
        return _err("rag_query", f"mcp-rag returned {exc.response.status_code}",
                    "Check MCP_RAG_API_TOKEN is set and matches the server, and that the collection exists.")
    except Exception as exc:
        return _err("rag_query", f"mcp-rag request failed: {exc}",
                    f"Verify mcp-rag is reachable at MCP_RAG_URL ({MCP_RAG_URL}).")

    results = []
    for hit in hits:
        payload = hit.get("payload") or {}
        results.append({
            "text": payload.get("text", ""),
            "source": payload.get("source", ""),
            "title": payload.get("title", ""),
            "url": payload.get("url", ""),
            "score": hit.get("score", 0.0),
        })
    return json.dumps({"query": params.query, "collection": params.collection,
                       "results": results, "no_results": len(results) == 0})


if __name__ == "__main__":
    mcp.run()
