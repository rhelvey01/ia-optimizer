"""Deterministic per-page fact extraction — matches schema/findings.schema.json's
`facts` definition field-for-field so downstream stages never need to reshape it.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

CTA_REGEX = re.compile(r"\b(book now|reserve now|check availability|book|reserve|select room|availability)\b", re.I)
EMAIL_REGEX = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
PHONE_REGEX = re.compile(r"(\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}")
COOKIE_REGEX = re.compile(r"cookie", re.I)
CONSENT_REGEX = re.compile(r"(accept|consent|agree)", re.I)
PRIVACY_REGEX = re.compile(r"privacy", re.I)
TERMS_REGEX = re.compile(r"terms", re.I)
CANCELLATION_REGEX = re.compile(r"cancellation", re.I)
TESTIMONIAL_REGEX = re.compile(r"(testimonial|guest review)", re.I)
FAQ_REGEX = re.compile(r"(faq|frequently asked question)", re.I)

TECH_SIGNATURES = [
    ("WordPress", ("wp-content", "wp-includes")),
    ("Shopify", ("cdn.shopify.com",)),
    ("Webflow", ("webflow.io", "data-wf-site")),
    ("Next.js", ("_next/static", "__next_data__")),
    ("React", ("data-reactroot", "react-dom")),
    ("GTM", ("googletagmanager.com/gtm.js",)),
]


def extract_facts(url: str, html: str, fetch_ms: float = 0.0) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    root_netloc = urlparse(url).netloc

    title = (soup.title.get_text(strip=True) if soup.title else "") or None
    meta_description = _meta_content(soup, "description")
    canonical_tag = soup.find("link", rel="canonical")
    canonical_href = canonical_tag.get("href") if canonical_tag and canonical_tag.get("href") else None
    meta_robots = _meta_content(soup, "robots")
    viewport = _meta_content(soup, "viewport")
    html_tag = soup.find("html")
    html_lang = html_tag.get("lang") if html_tag and html_tag.get("lang") else None

    headings = [
        {"level": int(node.name[1]), "text": node.get_text(strip=True)}
        for node in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])
        if node.get_text(strip=True)
    ]

    internal = external = empty = javascript = 0
    for a in soup.find_all("a"):
        href = (a.get("href") or "").strip()
        if not href or href == "#":
            empty += 1
            continue
        if href.lower().startswith("javascript:"):
            javascript += 1
            continue
        if urlparse(urljoin(url, href)).netloc == root_netloc:
            internal += 1
        else:
            external += 1

    images = soup.find_all("img")
    missing_alt = sum(1 for img in images if not (img.get("alt") or "").strip())
    lazy_loaded = sum(1 for img in images if (img.get("loading") or "").lower() == "lazy")
    missing_dimensions = sum(1 for img in images if not img.get("width") or not img.get("height"))

    forms = soup.find_all("form")
    inputs = soup.find_all("input")
    button_inputs = [i for i in inputs if (i.get("type") or "").lower() in ("submit", "button")]
    buttons = soup.find_all("button") + button_inputs

    cta_texts = [
        el.get_text(strip=True)
        for el in soup.find_all(["a", "button"])
        if el.get_text(strip=True) and CTA_REGEX.search(el.get_text(strip=True))
    ]

    open_graph = {t.get("property"): t.get("content", "") for t in soup.select("meta[property^='og:']") if t.get("property")}
    twitter_card = {t.get("name"): t.get("content", "") for t in soup.select("meta[name^='twitter:']") if t.get("name")}

    json_ld_types: list[str] = []
    for script in soup.select("script[type='application/ld+json']"):
        raw = script.get_text(strip=True)
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        json_ld_types.extend(_extract_ld_types(data))

    body_text = " ".join(
        node.get_text(strip=True)
        for node in soup.find_all(["p", "li", "span", "div", "h1", "h2", "h3", "h4"])
        if node.get_text(strip=True)
    )
    word_count = len(body_text.split())
    paragraph_count = sum(1 for p in soup.find_all("p") if p.get_text(strip=True))
    html_len = len(html) or 1
    text_to_html_ratio = round(min(len(body_text) / html_len, 1.0), 4)

    lowered_html = html.lower()
    trust_signals = {
        "cookie_banner": bool(COOKIE_REGEX.search(lowered_html) and CONSENT_REGEX.search(lowered_html)),
        "privacy_policy": bool(soup.find("a", href=PRIVACY_REGEX) or soup.find("a", string=PRIVACY_REGEX)),
        "terms": bool(soup.find("a", href=TERMS_REGEX) or soup.find("a", string=TERMS_REGEX)),
        "cancellation_policy": bool(CANCELLATION_REGEX.search(lowered_html)),
        "testimonials": bool(TESTIMONIAL_REGEX.search(lowered_html) or "Review" in json_ld_types or "AggregateRating" in json_ld_types),
        "faq": bool(FAQ_REGEX.search(lowered_html) or "FAQPage" in json_ld_types),
    }

    tech_fingerprint = [name for name, markers in TECH_SIGNATURES if any(m in lowered_html for m in markers)]

    return {
        "title": title,
        "title_length": len(title) if title else 0,
        "meta_description": meta_description,
        "meta_description_length": len(meta_description) if meta_description else 0,
        "canonical": urljoin(url, canonical_href) if canonical_href else None,
        "meta_robots": meta_robots,
        "viewport": viewport,
        "html_lang": html_lang,
        "headings": headings,
        # `broken` is filled in by the crawler after the full site graph is known —
        # a single page's HTML can't tell you whether its own links 404.
        "links": {"internal": internal, "external": external, "broken": 0, "empty": empty, "javascript": javascript},
        "images": {"count": len(images), "missing_alt": missing_alt, "lazy_loaded": lazy_loaded, "missing_dimensions": missing_dimensions},
        "forms": {"forms": len(forms), "inputs": len(inputs), "buttons": len(buttons)},
        "cta": {"detected": bool(cta_texts), "count": len(cta_texts), "examples": cta_texts[:5]},
        "open_graph": open_graph,
        "twitter_card": twitter_card,
        "json_ld_types": sorted(set(json_ld_types)),
        "contact_signals": {
            "email_present": bool(EMAIL_REGEX.search(html)),
            "phone_present": bool(PHONE_REGEX.search(body_text)),
        },
        "content": {"word_count": word_count, "paragraph_count": paragraph_count, "text_to_html_ratio": text_to_html_ratio},
        "response": {"size_bytes": len(html.encode("utf-8")), "fetch_ms": round(fetch_ms, 1)},
        "trust_signals": trust_signals,
        "tech_fingerprint": tech_fingerprint,
    }


def normalize_url(url: str) -> str:
    """Canonical form for dedup: drop fragment, strip a trailing slash on non-root paths,
    and collapse an empty root path to '/', so 'https://host', 'https://host/', '/x' and
    '/x/' don't crawl as distinct pages."""
    parsed = urlparse(url.split("#")[0])
    path = parsed.path
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    elif path == "":
        path = "/"
    rebuilt = parsed._replace(path=path, fragment="")
    return rebuilt.geturl()


def extract_internal_links(url: str, html: str) -> list[str]:
    """Absolute, normalized, deduped, same-host internal link targets — used for BFS + broken-link resolution."""
    soup = BeautifulSoup(html, "html.parser")
    root_netloc = urlparse(url).netloc
    links: list[str] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("javascript:", "mailto:", "tel:", "#")):
            continue
        absolute = normalize_url(urljoin(url, href))
        if urlparse(absolute).netloc == root_netloc and absolute not in seen:
            seen.add(absolute)
            links.append(absolute)
    return links


def _meta_content(soup: BeautifulSoup, name: str) -> str | None:
    tag = soup.find("meta", attrs={"name": name})
    content = tag.get("content", "").strip() if tag else ""
    return content or None


def _extract_ld_types(data) -> list[str]:
    types: list[str] = []
    if isinstance(data, list):
        for item in data:
            types.extend(_extract_ld_types(item))
    elif isinstance(data, dict):
        raw_type = data.get("@type")
        if isinstance(raw_type, str):
            types.append(raw_type)
        elif isinstance(raw_type, list):
            types.extend(t for t in raw_type if isinstance(t, str))
        if "@graph" in data:
            types.extend(_extract_ld_types(data["@graph"]))
    return types
