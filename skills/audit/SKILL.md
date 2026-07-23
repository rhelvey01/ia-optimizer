---
name: audit
description: Runs a five-lens hospitality website audit (SEO, Performance, Accessibility, GEO/AI-readiness, UX) from a Screaming Frog scan export plus live checks, and writes the findings brief in a fixed structure. Use when the user provides a site crawl/scan (Screaming Frog .xlsx/.csv) and asks for an audit, IA review, SEO/GEO/UX audit, or an audit brief for a hotel/resort/casino site.
---

# Hospitality Site Audit

Produce a consulting-grade, five-lens audit brief from a **provided Screaming Frog scan** plus **live checks**. This skill produces the brief *content* (Markdown, fixed structure). To render it as the presentable HTML deliverable, hand off to the **audit-brief** skill afterward.

The governing rule: **facts → rules → prose.** Every number and finding in the brief must come from a script output or a tool result. You write the prose that frames them; you never invent a finding, a metric, or a page.

## Inputs

- `scan_file` — a Screaming Frog "Internal: HTML" export (`.xlsx` or `.csv`). Required; this is the fact base.
- `site_url` — the live root URL, for the live checks (performance, accessibility, structured data). If absent, derive it from the scan's addresses.
- `sample` (optional) — specific URLs to run the expensive live checks on. Default: pick a template-representative set of ~5 (home, a property/casino, dining, a booking-entry page, a room listing).

## Process — run in this order

Do the deterministic layer first; it's the fact base. Then the live checks. Then write.

### 1. Ingest the scan (deterministic)
```bash
python3 scripts/scan_to_ia.py "<scan_file>" --csv assets/content.csv
```
This prints the **IA bullet list** (the page structure, for approval) and writes **`assets/content.csv`** (page structure for CMS upload). Capture the IA tree — it goes in the brief verbatim.

### 2. Compute SEO/content findings (deterministic)
```python
from ux_agent.services.ingest import ingest_screaming_frog
from ux_agent.services.rules import evaluate
pages = ingest_screaming_frog("<scan_file>")["pages"]
findings = evaluate(pages)   # each has category, severity, evidence, recommendation, effort
```
Also derive the snapshot stats (page count, template mix, median word count, % thin, missing-H1 count, over-length titles) from `pages`. These are the SEO, Content/UX, and structural facts.

### 3. Live checks on the sample (tools + script)
- **Performance** — call the `page_speed` MCP tool (mobile) on each sample URL. Record score, LCP, CLS, TBT.
- **Accessibility** — call the `accessibility_scan` MCP tool on each sample URL. Note which violations repeat across pages (repeated = template-level, a fix-once finding).
- **GEO / structured data** — run the bundled check:
  ```bash
  python3 scripts/geo_check.py <sample URLs...>
  ```
  Records llms.txt/ai.txt presence, robots AI-crawler rules, and per-page JSON-LD `@types` + OG/Twitter.

### 4. (Optional) Ground in benchmarks
If a benchmark database is configured, use `rag_query` for specific comparisons (one question per call). Attribute inline: "(ref: UX Benchmark DB)". If it returns nothing, say so — never invent a benchmark.

### 5. Write the brief
Only after steps 1–4 have produced real outputs. Use the exact structure below.

## Honesty rules

- If a tool fails or a page can't be measured, that is itself a finding ("LCP could not be measured on X — timed out"), not a silent omission.
- Live checks run on a **sample**, not all pages — say so explicitly in the Scope note.
- Distinguish measured from reasoned: SEO/content/structure are from the full scan; performance/a11y/GEO are sampled live; UX is reasoned from those. The brief's scope note must state this.
- Automated a11y (axe) covers ~30–40% of WCAG — recommend a manual pass; don't imply full conformance.

## Output structure (fixed)

Write to `assets/<Site> - IA Audit Brief.md` in exactly this order:

1. **Title + meta line** — Source, pages analyzed, prepared-for.
2. **Executive Summary** — 2–3 short paragraphs. Lead with the single root cause and the highest-leverage fix, framed as business impact (bookings, ranking, AI citation), not technical detail.
3. **Site Snapshot** — the deterministic stats + a Scope & method note stating what was full-crawl vs. sampled-live.
4. **Proposed Information Architecture — *for approval*** — the IA bullet list from step 1, verbatim, plus the one structural decision the stakeholder must make (e.g. flat vs. hub-and-spoke).
5. **Findings by lens** — one subsection each: **SEO · Performance · Accessibility · GEO · UX**. Every finding: what it is → why it matters (business impact) → evidence (the exact metric/column) → severity + effort.
6. **Prioritized Roadmap** — a table: # · Recommendation · Lenses · Impact · Effort · Priority (Quick Win / Strategic / Decide-now / Next-input).
7. **Closing Note** — 2–3 sentences for the stakeholder deciding whether to fund, naming the root problems and what unblocks the CMS load.

## Quality bar

Good: "Median page holds 81 words and 80% are under 200 — search engines and AI assistants have almost nothing to quote, which suppresses both ranking and citation. Fix at the template level, not page-by-page. **High · Significant.**"

Bad: "Content is thin. Add more words." — no number, no business framing, no severity.

## Then

Hand the finished brief to the **audit-brief** skill to render the presentable HTML deliverable.
