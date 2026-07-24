# UX Agent — AI-Powered Information Architecture Audits for Hospitality Websites

An MCP-based plugin that points Claude at a live hospitality website and produces a **consulting-grade creative brief** — covering SEO, hospitality UX, and GEO (generative engine optimization) — grounded in a real crawl, an automated accessibility scan, and a proprietary UX benchmark database.

Built by [Dux Research](https://duxresearch.com)

---

## What it does

Point it at a site, pick a lens, get a brief:

```
site: https://example-hotel.com
mode: seo | hospitality | geo | all
```

The agent then:

1. **Crawls** the site — full URL map, heading structure, internal link graph, orphan pages, broken links
2. **Scans** key pages for WCAG 2.1 AA violations (axe-core, post-JS-render)
3. **Queries** a private RAG knowledge base of UX benchmarks and analytics findings — every claim in the output is cited to its source, never presented as model intuition
4. **Cross-references** what the site *is* against what the evidence says it *should be*
5. **Outputs** a prioritized, business-framed creative brief: executive summary, findings by severity, and an impact/effort recommendation matrix

The brief is written for the stakeholder who funds the fixes — not the engineer who implements them. Every technical finding is translated to booking-funnel and discoverability impact.

## Configuration

Audit thresholds and defaults can now be controlled from a settings file or environment overrides:

```json
{
  "audit": {
    "crawl": {
      "max_depth": 3,
      "max_pages": 100
    },
    "rag": {
      "score_threshold": 0.35
    },
    "accessibility": {
      "level": "AA"
    }
  }
}
```

Supported environment overrides:
- `UX_AGENT_SETTINGS_FILE`
- `UX_AGENT_CRAWL_MAX_DEPTH`
- `UX_AGENT_CRAWL_MAX_PAGES`
- `UX_AGENT_RAG_SCORE_THRESHOLD`
- `UX_AGENT_A11Y_LEVEL`

`rag_query` retrieves through the mcp-rag service, which owns Qdrant — set in `.env`:
- `MCP_RAG_URL` (default `http://localhost:8000`) — the mcp-rag query server
- `MCP_RAG_API_TOKEN` — bearer token the mcp-rag server expects

This server holds no Qdrant credentials and loads no embedding model; mcp-rag embeds the query and runs hybrid retrieval.

`page_speed` uses `PAGESPEED_API_KEY` (optional; works keyless at low quota).

## Why hospitality

Hotel and resort sites have IA patterns generic auditors miss: booking-funnel friction, rate/room comparison clarity, local SEO tied to a physical property, amenity/policy discoverability (the stuff that drives pre-booking support calls), and — increasingly — whether property facts are stated in prose an AI search engine can actually extract and cite. The `geo` mode audits for that last one specifically: entity clarity, FAQ-formatted content, `llms.txt`, and facts trapped in PDFs or JS-only rendering.

## Architecture

The audit has two halves: **deterministic scan processing** (scripts + services, zero network) and **live checks** (the MCP server tools).

```mermaid
flowchart LR
    S["Screaming Frog<br/>scan (.xlsx/.csv)"] --> I["ingest + rules<br/>(ux_agent/services)"]
    I --> O["IA bullet list +<br/>content.csv (scripts)"]

    A["Claude<br/>drives the audit"] --> B["ux_agent_mcp<br/>(FastMCP, stdio)"]
    B --> P["page_speed<br/>(PageSpeed Insights)"]
    B --> E["accessibility_scan<br/>(Playwright + axe)"]
    B --> F["rag_query<br/>(mcp-rag)"]

    A --> I
```

- **`ux_agent/services/ingest.py`** — parses the Screaming Frog export into `{domain, pages[]}`
- **`ux_agent/services/rules.py`** — deterministic SEO/content rules → findings (facts → rules; the LLM writes prose from them)
- **`scripts/scan_to_ia.py`** — scan → IA bullet list (for the brief) + `content.csv` (for CMS upload)
- **`server.py`** — the MCP server: three read-only live-check tools (`page_speed`, `accessibility_scan`, `rag_query`) with Pydantic-validated schemas and actionable error shapes
- **RAG layer** — `rag_query` sends the question as plain text to mcp-rag's `/search`, which embeds it and runs hybrid (dense + sparse BM25) retrieval with a relevance floor, so below-threshold queries return `no_results` instead of a fabricated benchmark

## Design decisions

A few choices worth calling out, since they're where audit tools usually go wrong:

- **Evidence or it didn't happen.** The system prompt forbids findings that don't trace to a crawl result, a scan result, or a cited RAG chunk. An unreachable page is itself a finding, not a gap to paper over.
- **All tools are read-only** (`readOnlyHint: true` across the board). The plugin observes sites; it never touches them.
- **The "aesthetic" part is a rendering job, not an LLM job.** The prompt locks a strict Markdown structure precisely so a downstream step (PDF/webpage template) can style it consistently. Asking an LLM to be "pretty" in raw text is how you get inconsistent output.
- **One question per RAG call.** Batched multi-topic queries degrade retrieval quality; the prompt and the `rag_query` schema both enforce narrow queries.
- **Honest coverage limits.** Automated a11y scanning covers ~30–40% of WCAG criteria. The brief says so rather than implying a full audit.

## Quick start

```bash
cd ux-agent
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Local (stdio) — e.g. for Claude Desktop
python server.py
```

Claude Desktop config (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "ux_agent": {
      "command": "python",
      "args": ["/absolute/path/to/ux-agent/server.py"]
    }
  }
}
```

Then load `prompts/system-prompt.md` as your system prompt (or paste it into a Claude Project's instructions) and run:

> Audit <https://example-hotel.com> — mode: all

## Use as a Claude Cowork / Claude Code plugin

This repo is also packaged as an installable plugin — no manual MCP config editing required.

```
.claude-plugin/plugin.json   # plugin manifest
.mcp.json                    # registers the ux_agent MCP server (stdio, bundled)
skills/ux-audit/SKILL.md      # the audit skill — triggers on "audit this hotel site", "run an SEO/GEO audit", etc.
```

Install the plugin, then provide a Screaming Frog scan and ask for an audit. The deterministic scripts turn the scan into the IA + `content.csv`, and the MCP tools (`page_speed`, `accessibility_scan`, `rag_query`) supply the live checks that ground the brief.

## Project status

| Component | Status |
|---|---|
| Tool schemas + MCP server contract | ✅ Complete |
| System prompt (Fable 5) | ✅ Complete |
| Cowork/Claude Code plugin packaging | ✅ Complete |
| 