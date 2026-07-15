import argparse
import json
import os
from pathlib import Path

import httpx
from bs4 import BeautifulSoup
from qdrant_client import QdrantClient
from qdrant_client.http.models import PointStruct
from sentence_transformers import SentenceTransformer

QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY")
EMBEDDING_MODEL_NAME = os.getenv("EMBEDDING_MODEL_NAME", "sentence-transformers/all-MiniLM-L6-v2")


def _get_embedding_model() -> SentenceTransformer:
    return SentenceTransformer(EMBEDDING_MODEL_NAME)


def _get_qdrant_client() -> QdrantClient:
    kwargs = {"url": QDRANT_URL}
    if QDRANT_API_KEY:
        kwargs["api_key"] = QDRANT_API_KEY
    return QdrantClient(**kwargs)


def _page_to_markdown(html: str, source_url: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    lines = []

    if soup.title:
        lines.append(f"# {soup.title.string.strip()}")

    for h in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"]):
        level = int(h.name[1])
        lines.append(f"{'#' * level} {h.get_text(strip=True)}")

    for p in soup.find_all("p"):
        text = p.get_text(strip=True)
        if text:
            lines.append(text)

    for li in soup.find_all("li"):
        text = li.get_text(strip=True)
        if text:
            lines.append(f"- {text}")

    for a in soup.find_all("a", href=True):
        text = a.get_text(strip=True) or a["href"]
        lines.append(f"[{text}]({a['href']})")

    return "\n\n".join(lines)


def _normalize_text(text: str) -> str:
    return " ".join(text.split())


def _extract_markdown_from_url(url: str) -> str:
    response = httpx.get(url, timeout=30)
    response.raise_for_status()
    return _page_to_markdown(response.text, url)


def _batch_from_directory(directory: Path) -> list[dict]:
    docs = []
    for path in directory.rglob("*.html"):
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
        markdown = _page_to_markdown(text, str(path))
        docs.append({"id": str(path), "markdown": markdown, "source": str(path)})
    return docs


def _upsert_collection(collection_name: str, documents: list[dict]):
    client = _get_qdrant_client()
    if collection_name not in [c.name for c in client.get_collections()]:
        client.recreate_collection(
            collection_name=collection_name,
            vectors_config={"size": 384, "distance": Distance.COSINE},
        )

    model = _get_embedding_model()
    points = []
    for idx, doc in enumerate(documents):
        embedding = model.encode(doc["markdown"], convert_to_numpy=True, normalize_embeddings=True).tolist()
        points.append(
            PointStruct(id=doc["id"], vector=embedding, payload={"text": doc["markdown"], "source": doc["source"]})
        )

    client.upsert(collection_name=collection_name, points=points)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fetch website pages, convert to markdown, and upsert into Qdrant.")
    parser.add_argument("collection", help="Qdrant collection name")
    parser.add_argument("urls", nargs="*", help="URLs to fetch and index")
    parser.add_argument("--dir", help="Local directory of HTML files to index")
    args = parser.parse_args()

    docs = []
    if args.urls:
        for url in args.urls:
            markdown = _extract_markdown_from_url(url)
            docs.append({"id": url, "markdown": markdown, "source": url})

    if args.dir:
        docs.extend(_batch_from_directory(Path(args.dir)))

    if not docs:
        raise SystemExit("No URLs or directory provided.")

    _upsert_collection(args.collection, docs)
    print(f"Upserted {len(docs)} documents into {args.collection}.")
