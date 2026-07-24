import json
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

BOOKING_CTA_REGEX = re.compile(r"\b(book|reserve|check availability|availability|select room|book now|reserve now)\b", re.I)


def parse_page_html(url: str, html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    heading_nodes = soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])
    headings = []
    for node in heading_nodes:
        level = int(node.name[1]) if node.name and node.name.startswith("h") else 0
        text = node.get_text(strip=True)
        if text:
            headings.append({"level": level, "text": text})

    title = (soup.title.get_text(strip=True) if soup.title else "").strip()
    meta_description = ""
    meta_tag = soup.find("meta", attrs={"name": "description"})
    if meta_tag and meta_tag.get("content"):
        meta_description = meta_tag.get("content", "").strip()

    meta_robots = ""
    robots_tag = soup.find("meta", attrs={"name": "robots"})
    if robots_tag and robots_tag.get("content"):
        meta_robots = robots_tag.get("content", "").strip()

    meta = {
        "description": meta_description,
        "og": {},
        "robots": meta_robots,
    }
    for og_tag in soup.select("meta[property^='og:']"):
        key = og_tag.get("property", "")
        if key:
            meta["og"][key] = og_tag.get("content", "")

    structured_data = []
    for script in soup.select("script[type='application/ld+json']"):
        raw = script.get_text(strip=True)
        if raw:
            try:
                structured_data.append(json.loads(raw))
            except json.JSONDecodeError:
                continue

    ctas = []
    for anchor in soup.select("a[href]"):
        text = anchor.get_text(strip=True)
        href = anchor.get("href", "")
        if text and BOOKING_CTA_REGEX.search(text):
            ctas.append({"text": text, "href": urljoin(url, href)})

    images = soup.find_all("img")
    total_images = len(images)
    images_with_alt = sum(1 for img in images if (img.get("alt") or "").strip())
    alt_text_coverage = round(images_with_alt / total_images, 2) if total_images else 1.0

    body_text = " ".join(
        node.get_text(strip=True)
        for node in soup.find_all(["p", "li", "span", "div", "h1", "h2", "h3", "h4"])
        if node.get_text(strip=True)
    )
    text_excerpt = body_text[:2000]

    return {
        "url": url,
        "title": title,
        "lang": (soup.find("html") or {}).get("lang", "") if hasattr(soup.find("html"), "get") else "",
        "headings": headings,
        "meta": meta,
        "structured_data": structured_data,
        "ctas": ctas,
        "alt_text_coverage": alt_text_coverage,
        "text_excerpt": text_excerpt,
    }
