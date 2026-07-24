"""BFS site crawler (Task 2's crawl()). Crawl once; every downstream stage
(seo/perf/a11y/ai_readiness) reads the runs/{domain}/crawl.json this writes.
"""
from __future__ import annotations

import json
import re
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

from ux_agent.services.extract import extract_facts, extract_internal_links, normalize_url
from ux_agent.services.fetch_driver import FetchDriver

RUNS_DIR = Path("runs")
MAX_DEPTH_SAFETY = 6  # independent backstop; max_pages is the primary budget control

# Heuristic template classifier: URL path + title keywords. This is NOT DOM-structure
# similarity clustering — it's a cheap first pass. Upgrade path: fingerprint each page's
# tag-structure (e.g. simhash of the DOM skeleton) and cluster by similarity instead.
TEMPLATE_KEYWORDS = {
    "room-detail": ("room", "suite"),
    "offers": ("offer", "deal", "promo", "package"),
    "dining": ("dining", "restaurant", "menu", "bar"),
    "meetings": ("meeting", "event", "wedding", "conference"),
    "policy": ("policy", "terms", "privacy", "faq"),
    "contact": ("contact", "location", "directions"),
    "booking-entry": ("book", "reserve", "availability", "checkout"),
}


def classify_template(url: str, title: str | None) -> str:
    path = urlparse(url).path.lower().strip("/")
    if path == "":
        return "home"
    haystack = f"{path} {(title or '').lower()}"
    for template, keywords in TEMPLATE_KEYWORDS.items():
        if any(kw in haystack for kw in keywords):
            return template
    return "other"


def select_sample(pages: list[dict], sample_size: int = 10) -> list[str]:
    """Template-representative sample: highest-inlink page per template first,
    then round-robin to fill remaining slots. 'Sample, don't sweep.'"""
    by_template: dict[str, list[dict]] = {}
    for page in pages:
        by_template.setdefault(page["template"], []).append(page)
    for group in by_template.values():
        group.sort(key=lambda p: p.get("inlinks", 0), reverse=True)

    sample: list[str] = []
    templates = list(by_template.keys())
    idx = 0
    while len(sample) < sample_size and any(by_template.values()):
        template = templates[idx % len(templates)]
        group = by_template.get(template, [])
        if group:
            sample.append(group.pop(0)["url"])
        idx += 1
        if idx > sample_size * len(templates):
            break
    return sample


async def _fetch_robots(root_url: str) -> RobotFileParser:
    parser = RobotFileParser()
    robots_url = urljoin(root_url, "/robots.txt")
    parser.set_url(robots_url)
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
            response = await client.get(robots_url)
            parser.parse(response.text.splitlines() if response.status_code == 200 else [])
    except httpx.HTTPError:
        parser.parse([])
    return parser


async def _fetch_sitemap_urls(root_url: str) -> list[str]:
    # LIMITATION: flat /sitemap.xml only. If the root is a sitemap *index*
    # (<sitemapindex> pointing at child sitemaps), these <loc> values are
    # child-sitemap URLs, not pages — orphan detection would then compare page
    # URLs against sitemap files and mislabel everything. Common on large brand
    # sites; expand to follow nested sitemaps before trusting orphan_pages there.
    sitemap_url = urljoin(root_url, "/sitemap.xml")
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
            response = await client.get(sitemap_url)
            if response.status_code != 200:
                return []
            return re.findall(r"<loc>(.*?)</loc>", response.text)
    except httpx.HTTPError:
        return []


async def crawl(
    url: str,
    max_pages: int = 150,
    respect_robots: bool = True,
    sample_size: int = 10,
    scrapingbee_api_key: str | None = None,
) -> dict:
    url = normalize_url(url)
    root_netloc = urlparse(url).netloc
    domain = root_netloc
    started_dt = datetime.now(timezone.utc)
    run_id = f"run_{started_dt.strftime('%Y-%m-%dT%H-%M-%SZ')}_{domain.replace('.', '-')}"

    robots = await _fetch_robots(url) if respect_robots else None
    sitemap_urls = [normalize_url(u) for u in await _fetch_sitemap_urls(url)]

    visited: dict[str, dict] = {}
    link_targets: dict[str, list[str]] = {}
    inlink_count: dict[str, int] = {}
    queue: deque[tuple[str, int]] = deque([(url, 0)])
    queued: set[str] = {url}

    async with FetchDriver(scrapingbee_api_key=scrapingbee_api_key) as driver:
        while queue and len(visited) < max_pages:
            current_url, depth = queue.popleft()

            if robots is not None and not robots.can_fetch("*", current_url):
                continue

            try:
                result = await driver.fetch(current_url)
            except Exception as exc:
                visited[current_url] = {
                    "url": current_url, "final_url": current_url, "template": "other",
                    "fetch_driver": "local", "credits_used": 0, "status": 0, "fetch_ms": 0.0,
                    "facts": {}, "depth": depth, "error": str(exc),
                }
                continue

            # LIMITATION: dedup keys on the requested (normalized) URL, not
            # result.final_url. If /a 301s to /b and both are linked, the same
            # final page is crawled twice under two keys. Acceptable for the POC;
            # dedup on final_url here to fix.
            facts = extract_facts(current_url, result.html, result.fetch_ms)
            template = classify_template(current_url, facts.get("title"))

            visited[current_url] = {
                "url": current_url,
                "final_url": result.final_url,
                "template": template,
                "fetch_driver": result.driver,
                "credits_used": result.credits_used,
                "status": result.status,
                "fetch_ms": round(result.fetch_ms, 1),
                "facts": facts,
                "depth": depth,
            }

            if depth < MAX_DEPTH_SAFETY:
                targets = extract_internal_links(current_url, result.html)
                link_targets[current_url] = targets
                for link in targets:
                    inlink_count[link] = inlink_count.get(link, 0) + 1
                    if link not in queued and len(queued) < max_pages:
                        queued.add(link)
                        queue.append((link, depth + 1))

        cost_trail = [
            {"driver": driver_name, "requests": stats["requests"], "credits_used": stats["credits_used"]}
            for driver_name, stats in driver.cost_trail.items()
        ]

    # Broken-link resolution: only counted among targets we actually fetched
    # (targets outside the max_pages budget are "unknown," not "broken").
    for page_url, targets in link_targets.items():
        broken = sum(1 for t in targets if visited.get(t, {}).get("status", 200) >= 400)
        if "facts" in visited[page_url] and "links" in visited[page_url]["facts"]:
            visited[page_url]["facts"]["links"]["broken"] = broken

    fetched_urls = set(visited.keys())
    orphan_pages = [u for u in sitemap_urls if u not in fetched_urls and u not in inlink_count]

    pages = []
    for page_url, page in visited.items():
        page["inlinks"] = inlink_count.get(page_url, 0)
        pages.append(page)

    sample_urls = select_sample(pages, sample_size=sample_size)
    max_depth_reached = max((p["depth"] for p in pages), default=0)

    crawl_result = {
        "run_id": run_id,
        "domain": domain,
        "root_url": url,
        "started_at": started_dt.isoformat().replace("+00:00", "Z"),
        "completed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "respect_robots": respect_robots,
        "max_pages": max_pages,
        "pages_crawled": len(pages),
        "max_depth_reached": max_depth_reached,
        "sitemap_urls": sitemap_urls,
        "orphan_pages": orphan_pages,
        "sample_urls": sample_urls,
        "cost_trail": cost_trail,
        "pages": pages,
    }

    out_dir = RUNS_DIR / domain
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "crawl.json"
    out_path.write_text(json.dumps(crawl_result, indent=2))
    crawl_result["crawl_json_path"] = str(out_path)

    return crawl_result
