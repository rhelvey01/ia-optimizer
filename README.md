# image-to-mermaid

Local FastAPI service: image → vision LLM → Mermaid diagram or structured markdown.

## Stack
- **FastAPI** — API + static file server
- **Ollama** — local vision inference (llama3.2-vision, llava:13b, moondream)
- **Mermaid.js** — client-side diagram rendering (loaded from CDN)

---

## Setup

```bash
# 1. Pull a vision model (if not already done)
ollama pull llama3.2-vision
# or: ollama pull llava:13b

# 2. Create venv & install deps
cd image-to-mermaid
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 3. Start the server
uvicorn app.main:app --host 0.0.0.0 --port 8010 --reload
```

Open: **http://localhost:8010**

---

## Usage

### Web UI
1. Paste an image URL **or** drag-and-drop an image file
2. Choose output format: **Mermaid diagram** or **Structured text**
3. Select your vision model
4. Click **Run →**

The right panel shows:
- **Vision analysis** — raw LLM description of the image
- **Output** — Mermaid code + live rendered diagram, or structured markdown

### API (curl)

```bash
# From URL
curl -X POST http://localhost:8010/process/url \
  -F "image_url=https://example.com/diagram.png" \
  -F "output_type=mermaid" \
  -F "model=llama3.2-vision"

# From file upload
curl -X POST http://localhost:8010/process/upload \
  -F "file=@/path/to/image.png" \
  -F "output_type=mermaid" \
  -F "model=llama3.2-vision"
```

Response:
```json
{
  "analysis": "...",
  "output": "flowchart TD\n  A[Start] --> B[Process]...",
  "output_type": "mermaid",
  "model_used": "llama3.2-vision"
}
```

---

## Prompt chain

```
Image → Ollama vision (llama3.2-vision) → structured analysis
                                        ↓
                        text-only LLM → Mermaid code or markdown
```

Two-pass design keeps the vision call focused on observation, not formatting.
The second pass is model-agnostic — swap to any local model for the conversion step.

---

## Config

Edit `app/main.py` top block:

| Variable | Default | Notes |
|---|---|---|
| `OLLAMA_URL` | `http://localhost:11434` | Change if Ollama runs in Docker |
| `DEFAULT_MODEL` | `llama3.2-vision` | Any Ollama vision model |

If Ollama is running in Docker and FastAPI is on host, set:
```python
OLLAMA_URL = "http://host.docker.internal:11434"
```

---

## Outputs

Saved files land in `outputs/` — `.mmd` for Mermaid, `.md` for text.
To render `.mmd` files locally: `mmdc -i output.mmd -o output.svg` (requires `@mermaid-js/mermaid-cli`).
