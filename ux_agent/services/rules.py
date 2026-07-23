"""Deterministic SEO/content rules over an ingested Screaming Frog scan.

Pure functions, zero network: pages in -> findings out. Every finding traces to
a specific column value in the scan (the `evidence` string), so the brief the
skill writes is grounded in inspectable facts rather than model intuition.

Only rules the scan can actually support live here — Screaming Frog sees SEO,
content, and link-graph signals, but nothing about images/forms/CTAs/a11y, so
this module deliberately stays in the seo + content lanes.
"""
from __future__ import annotations

from urllib.parse import urlparse

# Thresholds. Titles/descriptions use Google's rough truncation budgets;
# thin-content and depth bars are conservative so we flag outliers, not norms.
TITLE_MAX = 60
TITLE_MIN = 30
META_MAX = 160
META_MIN = 70
THIN_WORDS = 150
THIN_SITE_WORDS = 200
THIN_SITE_SHARE = 0.30
DEEP_CRAWL = 4

SEVERITY_WEIGHT = {"critical": 40, "high": 25, "medium": 12, "low": 5}
EFFORT_RANK = {"trivial": 0, "moderate": 1, "significant": 2}


def _has_h1(page: dict) -> bool:
    return any(h.get("level") == 1 for h in page["facts"].get("headings", []))


def evaluate(pages: list[dict]) -> list[dict]:
    """Run every rule over the pages; return findings sorted by impact_rank."""
    findings: list[dict] = []
    for page in pages:
        findings.extend(_page_rules(page))
    findings.extend(_site_rules(pages))

    # impact_rank: most severe first, ties broken by lower effort (quicker win).
    findings.sort(key=lambda f: (-SEVERITY_WEIGHT[f["severity"]], EFFORT_RANK[f["effort"]]))
    for i, f in enumerate(findings, start=1):
        f["impact_rank"] = i
    return findings


def score(findings: list[dict]) -> dict:
    """Deterministic 0-100 per category: start at 100, subtract severity weight
    per finding, floor at 0. `basis` lists the finding ids that drove it."""
    categories = ("seo", "content")
    scores: dict[str, dict] = {}
    for cat in categories:
        cat_findings = [f for f in findings if f["category"] == cat]
        penalty = sum(SEVERITY_WEIGHT[f["severity"]] for f in cat_findings)
        scores[cat] = {
            "score": max(0, 100 - penalty),
            "basis": [f["id"] for f in cat_findings],
        }
    overall_penalty = sum(SEVERITY_WEIGHT[f["severity"]] for f in findings)
    scores["overall"] = {
        "score": max(0, 100 - overall_penalty),
        "basis": [f["id"] for f in findings],
    }
    return scores


def _finding(page_url, template, category, severity, finding, evidence, recommendation, effort) -> dict:
    slug = f"{category}_{finding.lower().replace(' ', '_')[:24]}"
    key = urlparse(page_url).path if page_url else "site"
    return {
        "id": f"{slug}_{abs(hash(key)) % 100000:05d}",
        "page_url": page_url,
        "template": template,
        "category": category,
        "severity": severity,
        "finding": finding,
        "evidence": evidence,
        "recommendation": recommendation,
        "effort": effort,
        "source": "scan",
    }


def _page_rules(page: dict) -> list[dict]:
    url = page["url"]
    t = page["template"]
    f = page["facts"]
    out: list[dict] = []

    title = f.get("title")
    tlen = f.get("title_length") or 0
    if not title:
        out.append(_finding(url, t, "seo", "high", "Missing page title",
                            "Title 1 is empty", "Add a unique, descriptive <title> under 60 characters.", "trivial"))
    elif tlen > TITLE_MAX:
        out.append(_finding(url, t, "seo", "medium", "Title too long",
                            f"Title 1 is {tlen} characters (>{TITLE_MAX}), risking truncation in search results",
                            f"Tighten the title to under {TITLE_MAX} characters, leading with the primary keyword.", "trivial"))
    elif tlen < TITLE_MIN:
        out.append(_finding(url, t, "seo", "low", "Title too short",
                            f"Title 1 is {tlen} characters (<{TITLE_MIN}), likely underusing the SERP space",
                            "Expand the title to describe the page's value and include a location/keyword.", "trivial"))

    mlen = f.get("meta_description_length") or 0
    if not f.get("meta_description"):
        out.append(_finding(url, t, "seo", "medium", "Missing meta description",
                            "Meta Description 1 is empty",
                            "Write a unique 140-160 character description leading with the page's value prop.", "trivial"))
    elif mlen > META_MAX:
        out.append(_finding(url, t, "seo", "low", "Meta description too long",
                            f"Meta Description 1 is {mlen} characters (>{META_MAX})",
                            f"Trim the meta description to under {META_MAX} characters.", "trivial"))
    elif mlen < META_MIN:
        out.append(_finding(url, t, "seo", "low", "Meta description too short",
                            f"Meta Description 1 is {mlen} characters (<{META_MIN})",
                            f"Expand the meta description toward 140-160 characters.", "trivial"))

    if not _has_h1(page):
        out.append(_finding(url, t, "seo", "high", "Missing H1 heading",
                            "No H1 detected on the page",
                            "Add a single, descriptive H1 that states what the page is about.", "moderate"))

    canonical = f.get("canonical")
    if not canonical:
        out.append(_finding(url, t, "seo", "medium", "Missing canonical",
                            "No canonical link element",
                            "Add a self-referencing canonical tag to consolidate ranking signals.", "trivial"))

    seo = f.get("seo", {})
    if (seo.get("indexability") or "").lower() != "indexable":
        out.append(_finding(url, t, "seo", "high", "Page not indexable",
                            f"Indexability is '{seo.get('indexability')}' ({seo.get('indexability_status')})",
                            "Confirm this page should be excluded from search; if not, remove the noindex/canonical/robots block.", "moderate"))
    if (seo.get("near_duplicates") or 0) > 0:
        out.append(_finding(url, t, "content", "medium", "Near-duplicate content",
                            f"{seo.get('near_duplicates')} near-duplicate page(s); closest: {seo.get('closest_near_duplicate')}",
                            "Differentiate the copy or consolidate the duplicates behind one canonical URL.", "moderate"))
    if (seo.get("crawl_depth") or 0) > DEEP_CRAWL:
        out.append(_finding(url, t, "seo", "low", "Deep crawl depth",
                            f"Crawl depth is {seo.get('crawl_depth')} clicks from the homepage",
                            "Add internal links from higher-level hub pages to shorten the path to this page.", "moderate"))

    wc = f.get("content", {}).get("word_count") or 0
    if wc < THIN_WORDS:
        out.append(_finding(url, t, "content", "medium", "Thin content",
                            f"Word count is {wc} (<{THIN_WORDS})",
                            "Expand the copy to cover amenities, policies, and answers to pre-booking questions.", "moderate"))
    return out


def _site_rules(pages: list[dict]) -> list[dict]:
    out: list[dict] = []
    total = len(pages)
    if not total:
        return out

    # Site-wide thin-content pattern (more actionable than N per-page findings).
    thin = sum(1 for p in pages if (p["facts"].get("content", {}).get("word_count") or 0) < THIN_SITE_WORDS)
    if thin / total >= THIN_SITE_SHARE:
        out.append(_finding(None, None, "content", "high", "Thin content is site-wide",
                            f"{thin} of {total} pages ({round(100*thin/total)}%) are under {THIN_SITE_WORDS} words",
                            "Treat content depth as a template-level fix, not page-by-page: set a minimum content spec per template (room, dining, offers) covering amenities, policies, and FAQs.", "significant"))

    # Duplicate titles across the site.
    from collections import Counter
    titles = Counter(p["facts"].get("title") for p in pages if p["facts"].get("title"))
    dupes = {t: c for t, c in titles.items() if c > 1}
    if dupes:
        example = next(iter(dupes))
        out.append(_finding(None, None, "seo", "medium", "Duplicate page titles",
                            f"{len(dupes)} title(s) repeat across pages, e.g. {example!r} on {dupes[example]} pages",
                            "Make every title unique so search engines don't have to guess which page to rank.", "moderate"))
    return out
