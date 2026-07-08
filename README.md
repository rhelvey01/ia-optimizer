# IA Optimizer — AI-Powered Information Architecture Audits for Hospitality Websites

An MCP-based plugin that points Claude at a live hospitality website and produces a **consulting-grade creative brief** — covering SEO, hospitality UX, and GEO (generative engine optimization) — grounded in a real crawl, an automated accessibility scan, and a proprietary UX benchmark database.

Built by [Randy Helvey](https://randyhelvey.com) · [Dux Research](https://duxresearch.com)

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

## Why hospitality

Hotel and resort sites have IA patterns generic auditors miss: booking-funnel friction, rate/room comparison clarity, local SEO tied to a physical property, amenity/policy discoverability (the stuff that drives pre-booking support calls), and — increasingly — whether property facts are stated in prose an AI search engine can actually extract and cite. The `geo` mode audits for that last one specifically: entity clarity, FAQ-formatted content, `llms.txt`, and facts trapped in PDFs or JS-only rendering.

## Architecture

```
┌─────────────┐     ┌──────────────────────┐     ┌─────────────────┐
│ Claude       │────▶│ ia_optimizer_mcp     │────▶│ crawl_site       │──▶ target site
│ (Fable 5)    │     │ (FastMCP / stdio or  │     │ fetch_page       │──▶ target site
│ system prompt│     │  streamable HTTP)    │     │ accessibility_   │──▶ Playwright+axe
│ drives the   │     │                      │     │   scan           │
│ audit loop   │     │                      │     │ rag_query        │──▶ Qdrant (hybrid
└─────────────┘     └──────────────────────┘     └─────────────────┘    BM25+semantic,
                                                                          RRF fusion)
```

- **`prompts/system-prompt.md`** — the Fable 5 system prompt that sequences the audit (tools-before-writing, per-mode evaluation criteria, citation discipline, locked output template)
- **`server.py`** — the MCP server: four read-only tools with Pydantic-validated schemas and actionable error shapes
- **RAG layer** — Qdrant collections (`ux_benchmarks`, `analytics_findings`, `hospitality_patterns`) with hybrid retrieval and a relevance floor: below-threshold queries return an explicit `no_results` so the agent reports "no benchmark found" instead of fabricating one

## Design decisions

A few choices worth calling out, since they're where audit tools usually go wrong:

- **Evidence or it didn't happen.** The system prompt forbids findings that don't trace to a crawl result, a scan result, or a cited RAG chunk. An unreachable page is itself a finding, not a gap to paper over.
- **All tools are read-only** (`readOnlyHint: true` across the board). The plugin observes sites; it never touches them.
- **The "aesthetic" part is a rendering job, not an LLM job.** The prompt locks a strict Markdown structure precisely so a downstream step (PDF/webpage template) can style it consistently. Asking an LLM to be "pretty" in raw text is how you get inconsistent output.
- **One question per RAG call.** Batched multi-topic queries degrade retrieval quality; the prompt and the `rag_query` schema both enforce narrow queries.
- **Honest coverage limits.** Automated a11y scanning covers ~30–40% of WCAG criteria. The brief says so rather than implying a full audit.

## Quick start

```bash
git clone https://github.com/<you>/ia-optimizer.git
cd ia-optimizer
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Local (stdio) — e.g. for Claude Desktop
python server.py
```

Claude Desktop config (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "ia_optimizer": {
      "command": "python",
      "args": ["/absolute/path/to/ia-optimizer/server.py"]
    }
  }
}
```

Then load `prompts/system-prompt.md` as your system prompt (or paste it into a Claude Project's instructions) and run:

> Audit https://example-hotel.com — mode: all

## Project status

| Component | Status |
|---|---|
| Tool schemas + MCP server contract | ✅ Complete |
| System prompt (Fable 5) | ✅ Complete |
| Crawler implementation | 🔲 In progress |
| Accessibility scan (Playwright + axe-core) | 🔲 In progress |
| RAG collections + hybrid retrieval | 🔲 In progress |
| Brief rendering layer (Markdown → styled PDF) | 🔲 Planned |
| Evaluation set (10 QA pairs per MCP eval guidance) | 🔲 Planned |

## About

This is a portfolio project demonstrating end-to-end AI product delivery: problem framing, agent/prompt architecture, MCP tool design, retrieval engineering, and stakeholder-grade output design — the full arc from technical build to business deliverable. It draws on 6+ years of hospitality-tech delivery experience (40+ site launches) at the intersection of web IA and AI tooling.

**License:** MIT
