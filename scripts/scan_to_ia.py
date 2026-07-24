#!/usr/bin/env python3
"""POC: Screaming Frog scan CSV/XLSX -> (1) IA bullet list for the brief,
(2) content.csv for CMS upload of the page structure.

Usage:
    python3 scripts/scan_to_ia.py [scan_file] [--csv assets/content.csv]

Both outputs are derived from the URL hierarchy in the scan, labeled with each
page's actual <title> where present.
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from ux_agent.services.ingest import ingest_screaming_frog  # noqa: E402

DEFAULT_SCAN = REPO_ROOT / "assets" / "Pearl River Resort live site crawl 7.16.26.xlsx"
DEFAULT_CSV = REPO_ROOT / "assets" / "content.csv"


def _label(title: str | None, slug: str) -> str:
    """Human label for a nav node: the page title's lead segment, else the slug."""
    if title:
        # Titles are often "Page Name | Brand | Extra" — take the first segment.
        return title.split("|")[0].split("-")[0].strip()
    return slug.replace("-", " ").replace("_", " ").title() or "Home"


def build_tree(pages: list[dict]) -> dict:
    """Nested dict tree keyed by path segment. Each node carries its page (if a
    real page exists at that path) and its children."""
    root: dict = {"segment": "", "page": None, "children": {}}
    for page in pages:
        path = urlparse(page["url"]).path.strip("/")
        node = root
        if path == "":
            node["page"] = page
            continue
        for seg in path.split("/"):
            node = node["children"].setdefault(seg, {"segment": seg, "page": None, "children": {}})
        node["page"] = page
    return root


def render_bullets(node: dict, depth: int = 0, lines: list[str] | None = None) -> list[str]:
    lines = lines if lines is not None else []
    for seg, child in sorted(node["children"].items()):
        page = child["page"]
        title = page["facts"]["title"] if page else None
        indent = "  " * depth
        lines.append(f"{indent}- {_label(title, seg)}")
        render_bullets(child, depth + 1, lines)
    return lines


def flatten(node: dict, parent_url: str, depth: int, rows: list[dict]) -> None:
    for seg, child in sorted(node["children"].items()):
        page = child["page"]
        url = page["url"] if page else ""
        facts = page["facts"] if page else {}
        rows.append({
            "Title": _label(facts.get("title"), seg),
            "URL": url,
            "Slug": seg,
            "Parent URL": parent_url,
            "Depth": depth,
            "Template": page["template"] if page else "section",
            "Meta Description": facts.get("meta_description") or "",
        })
        flatten(child, url or parent_url, depth + 1, rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scan_file", nargs="?", default=str(DEFAULT_SCAN))
    parser.add_argument("--csv", default=str(DEFAULT_CSV), help="Path to write content.csv")
    args = parser.parse_args()

    data = ingest_screaming_frog(args.scan_file)
    pages = data["pages"]
    tree = build_tree(pages)

    # (1) IA bullet list — the thing that goes in the brief for approval.
    home = tree.get("page")
    home_label = _label(home["facts"]["title"], "") if home else data["domain"]
    print(f"# {home_label} — Information Architecture\n")
    print(f"- Home")
    for line in render_bullets(tree, depth=1):
        print(line)

    # (2) content.csv — page structure for CMS upload once approved.
    rows: list[dict] = []
    if home:
        rows.append({
            "Title": home_label, "URL": home["url"], "Slug": "", "Parent URL": "",
            "Depth": 0, "Template": home["template"],
            "Meta Description": home["facts"].get("meta_description") or "",
        })
    flatten(tree, home["url"] if home else "", 1, rows)

    fields = ["Title", "URL", "Slug", "Parent URL", "Depth", "Template", "Meta Description"]
    with open(args.csv, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(f"\n[wrote {len(rows)} rows to {args.csv}]", file=sys.stderr)


if __name__ == "__main__":
    main()
