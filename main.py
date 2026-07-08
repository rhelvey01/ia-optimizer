"""
image-to-mermaid: Local FastAPI service
Accepts image URL or upload → Ollama vision → text/Mermaid output
"""

import base64
import httpx
import re
from io import BytesIO
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# ── Config ────────────────────────────────────────────────────────────────────
OLLAMA_URL = "http://localhost:11434"
DEFAULT_MODEL = "llama3.2-vision"   # swap to "llava:13b" if preferred
STATIC_DIR = Path(__file__).parent.parent / "static"
OUTPUTS_DIR = Path(__file__).parent.parent / "outputs"
OUTPUTS_DIR.mkdir(exist_ok=True)

app = FastAPI(title="image-to-mermaid", version="1.0.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# ── Prompts ───────────────────────────────────────────────────────────────────
ANALYZE_PROMPT = """You are a technical diagram analyst.
Examine this image carefully and describe:
1. The TYPE of content (flowchart, sequence diagram, ER diagram, architecture diagram, table, chart, whiteboard sketch, screenshot, other)
2. All NODES / ENTITIES present (names, labels, IDs)
3. All CONNECTIONS / RELATIONSHIPS (direction, label if any)
4. Any DATA VALUES or annotations visible
5. Overall STRUCTURE and hierarchy

Be precise and exhaustive. Use exact text you see in the image."""

MERMAID_PROMPT = """You are a Mermaid diagram expert.
Convert the following image analysis into a valid Mermaid diagram.

Analysis:
{analysis}

Rules:
- Output ONLY the raw Mermaid code block — no prose, no markdown fences, no explanation
- Choose the most appropriate diagram type: flowchart LR/TD, sequenceDiagram, erDiagram, classDiagram, gantt
- Use exact labels from the analysis
- If the content is a table or chart (not a diagram), output a clean markdown table instead
- If the content cannot be represented as Mermaid, output a structured markdown summary

Start output directly with the diagram type keyword (e.g. "flowchart TD" or "sequenceDiagram")."""

TEXT_PROMPT = """You are a technical content extractor.
Extract all meaningful content from the following image analysis as clean, structured markdown.

Analysis:
{analysis}

Format:
- Use ## headings for major sections
- Use bullet lists for enumerated items
- Use tables for structured data
- Preserve exact terminology from the source
- No filler, no interpretation beyond what's visible"""


# ── Helpers ───────────────────────────────────────────────────────────────────
async def fetch_image_as_b64(url: str) -> str:
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.get(url)
        r.raise_for_status()
        return base64.b64encode(r.content).decode()


async def ollama_vision(image_b64: str, prompt: str, model: str) -> str:
    payload = {
        "model": model,
        "prompt": prompt,
        "images": [image_b64],
        "stream": False,
    }
    async with httpx.AsyncClient(timeout=120) as client:
        r = await client.post(f"{OLLAMA_URL}/api/generate", json=payload)
        r.raise_for_status()
        return r.json()["response"].strip()


async def ollama_text(prompt: str, model: str = "llama3.2") -> str:
    """Second-pass text-only call to refine/convert analysis."""
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
    }
    async with httpx.AsyncClient(timeout=60) as client:
        r = await client.post(f"{OLLAMA_URL}/api/generate", json=payload)
        r.raise_for_status()
        return r.json()["response"].strip()


def extract_mermaid(raw: str) -> str:
    """Strip accidental markdown fences if model adds them."""
    raw = re.sub(r"^```(?:mermaid)?\s*", "", raw, flags=re.MULTILINE)
    raw = re.sub(r"```\s*$", "", raw, flags=re.MULTILINE)
    return raw.strip()


# ── Models ────────────────────────────────────────────────────────────────────
class ProcessResult(BaseModel):
    analysis: str
    output: str
    output_type: Literal["mermaid", "markdown"]
    model_used: str


# ── Routes ────────────────────────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
async def index():
    return (STATIC_DIR / "index.html").read_text()


@app.get("/models")
async def list_models():
    """Return available Ollama models."""
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(f"{OLLAMA_URL}/api/tags")
        r.raise_for_status()
        models = [m["name"] for m in r.json().get("models", [])]
    return {"models": models}


@app.post("/process/url")
async def process_url(
    image_url: str = Form(...),
    output_type: Literal["mermaid", "text"] = Form("mermaid"),
    model: str = Form(DEFAULT_MODEL),
):
    try:
        image_b64 = await fetch_image_as_b64(image_url)
    except Exception as e:
        raise HTTPException(400, f"Could not fetch image: {e}")
    return await _process(image_b64, output_type, model)


@app.post("/process/upload")
async def process_upload(
    file: UploadFile = File(...),
    output_type: Literal["mermaid", "text"] = Form("mermaid"),
    model: str = Form(DEFAULT_MODEL),
):
    data = await file.read()
    image_b64 = base64.b64encode(data).decode()
    return await _process(image_b64, output_type, model)


async def _process(image_b64: str, output_type: str, model: str) -> JSONResponse:
    # Step 1: vision analysis
    try:
        analysis = await ollama_vision(image_b64, ANALYZE_PROMPT, model)
    except Exception as e:
        raise HTTPException(500, f"Ollama vision error: {e}")

    # Step 2: convert to target format (text-only pass, faster)
    if output_type == "mermaid":
        prompt = MERMAID_PROMPT.format(analysis=analysis)
        raw = await ollama_text(prompt)
        output = extract_mermaid(raw)
        out_type = "mermaid"
    else:
        prompt = TEXT_PROMPT.format(analysis=analysis)
        output = await ollama_text(prompt)
        out_type = "markdown"

    return JSONResponse(
        ProcessResult(
            analysis=analysis,
            output=output,
            output_type=out_type,
            model_used=model,
        ).model_dump()
    )


@app.post("/save")
async def save_output(content: str = Form(...), filename: str = Form("output.md")):
    out_path = OUTPUTS_DIR / filename
    out_path.write_text(content)
    return {"saved": str(out_path)}
