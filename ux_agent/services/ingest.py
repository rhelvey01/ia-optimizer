"""Parse a Screaming Frog SEO Spider export (the 'Internal: HTML' report) into
a simple in-memory structure: {domain, pages[]}.

Scan data arrives as a Screaming Frog .xlsx/.csv file. This module only parses
it — it writes nothing to disk. Callers do what they want with the pages.
"""
from __future__ import annotations

import csv
import warnings
from pathlib import Path
from urllib.parse import urlparse

# Template classifier keyed on URL path + title.
TEMPLATE_KEYWORDS = {
    "room-detail": ("room", "suite", "accommodation"),
    "offers": ("offer", "deal", "promo", "package", "rewards"),
    "dining": ("dining", "restaurant", "menu", "bar", "lounge"),
    "meetings": ("meeting", "event", "wedding", "conference", "group"),
    "policy": ("policy", "terms", "privacy", "faq", "accessibility", "covid"),
    "contact": ("contact", "location", "directions"),
    "booking-entry": ("book", "reserve", "availability", "checkout", "sportsbook", "gaming"),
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


def _num(value) -> float | int | None:
    if value is None or value == "":
        return None
    try:
        f = float(value)
        return int(f) if f.is_integer() else f
    except (TypeError, ValueError):
        return None


def _text(value) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def _row_to_page(row: dict[str, object]) -> dict:
    """Map one Screaming Frog row (header->value) to a normalized page record.

    Only columns Screaming Frog actually exports are populated; facts the CSV
    can't know (images, forms, CTAs, JSON-LD types, trust signals, tech
    fingerprint) are left absent — the facts schema requires none of them.
    """
    url = _text(row.get("Address")) or ""
    title = _text(row.get("Title 1"))
    redirect_url = _text(row.get("Redirect URL"))

    headings = []
    for col, level in (("H1-1", 1), ("H2-1", 2), ("H2-2", 2)):
        text = _text(row.get(col))
        if text:
            headings.append({"level": level, "text": text})

    facts = {
        "title": title,
        "title_length": _num(row.get("Title 1 Length")) or 0,
        "meta_description": _text(row.get("Meta Description 1")),
        "meta_description_length": _num(row.get("Meta Description 1 Length")) or 0,
        "canonical": _text(row.get("Canonical Link Element 1")),
        "meta_robots": _text(row.get("Meta Robots 1")),
        "html_lang": _text(row.get("Language")),
        "headings": headings,
        "content": {
            "word_count": _num(row.get("Word Count")) or 0,
            "text_ratio": _num(row.get("Text Ratio")),
            "flesch_reading_ease": _num(row.get("Flesch Reading Ease Score")),
            "readability": _text(row.get("Readability")),
            "spelling_errors": _num(row.get("Spelling Errors")) or 0,
            "grammar_errors": _num(row.get("Grammar Errors")) or 0,
        },
        "response": {
            "size_bytes": _num(row.get("Size (bytes)")),
            "response_time_s": _num(row.get("Response Time")),
        },
        # SEO/link-graph signals Screaming Frog computes across the whole crawl.
        "seo": {
            "indexability": _text(row.get("Indexability")),
            "indexability_status": _text(row.get("Indexability Status")),
            "crawl_depth": _num(row.get("Crawl Depth")),
            "inlinks": _num(row.get("Inlinks")) or 0,
            "unique_inlinks": _num(row.get("Unique Inlinks")) or 0,
            "outlinks": _num(row.get("Outlinks")) or 0,
            "external_outlinks": _num(row.get("External Outlinks")) or 0,
            "near_duplicates": _num(row.get("No. Near Duplicates")) or 0,
            "closest_near_duplicate": _text(row.get("Closest Near Duplicate Match")),
        },
    }

    return {
        "url": url,
        "final_url": redirect_url or url,
        "template": classify_template(url, title),
        "status": int(_num(row.get("Status Code")) or 0),
        "redirect_url": redirect_url,
        "inlinks": facts["seo"]["inlinks"],
        "facts": facts,
    }


def _read_xlsx(path: Path) -> list[dict[str, object]]:
    import openpyxl

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    # Screaming Frog's HTML report is the first (often only) sheet.
    ws = wb[wb.sheetnames[0]]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []
    headers = [str(h) if h is not None else "" for h in rows[0]]
    return [dict(zip(headers, r)) for r in rows[1:] if any(c is not None for c in r)]


def _read_csv(path: Path) -> list[dict[str, object]]:
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def ingest_screaming_frog(path: str | Path) -> dict:
    """Parse a Screaming Frog .xlsx or .csv export. Returns {domain, pages[]}."""
    path = Path(path)
    rows = _read_xlsx(path) if path.suffix.lower() in (".xlsx", ".xlsm") else _read_csv(path)
    pages = [_row_to_page(r) for r in rows if _text(r.get("Address"))]
    domain = urlparse(pages[0]["url"]).netloc if pages else "unknown"
    return {"domain": domain, "pages": pages}
