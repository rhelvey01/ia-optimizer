---
name: audit-brief
description: Renders a finished audit brief into a presentable, theme-aware HTML deliverable (published as an Artifact) using the studio's fixed visual template. Use after the `audit` skill has produced the brief Markdown, or whenever the user asks to make an audit brief presentable, styled, shareable, or client-ready.
---

# Audit Brief — Presentable Render

Turns the audit brief content into the polished HTML deliverable stakeholders sign off on. The visual system is fixed and lives in `brief-template.html`; your job is to pour the brief's content into it, not to redesign it. This is the "aesthetic is a rendering job, not an LLM job" step — consistency comes from reusing the template, so two briefs look like the same product.

## Input

A finished audit brief in Markdown (from the `audit` skill), e.g. `assets/<Site> - IA Audit Brief.md`. If it doesn't exist yet, run the `audit` skill first — do not fabricate findings here.

## How to render

1. **Read** the brief Markdown and `skills/audit-brief/brief-template.html`.
2. **Copy the template** to `assets/<site-slug>-audit-brief.html`.
3. **Populate every section** by replicating the component patterns the template comments describe — do not alter the `<style>` block:
   - Masthead: site name, source/date, pages, prepared-for.
   - **01 Executive Summary** — `.lede` thesis + supporting paragraphs, then a 3-up `.stats` band of the headline numbers.
   - **02 Scorecard** — one `.lens` per lens; the worst-performing lens gets `class="lens crit"` (red stripe + `.verdict.crit`), the rest `class="lens warn"`.
   - **03 Snapshot** — `.facts` grid; wrap alarming numbers in `<span class="em">`; end with a `.callout` scope note.
   - **04 IA** — the IA tree as `.sitemap` (top node Home, `.l2` children, `.leaves` for permutation lists); end with a `.callout.warn` holding the structural decision.
   - **05 Findings** — one `<section>` per lens; each finding a `.rec` with a severity `.chip` (high/med/low) + an `.effort` chip. Give the Performance lens its metrics table in a `.table-scroll`.
   - **06 Roadmap** — the roadmap table; priority cells use `<span class="prio qw|st|dn|ni">`.
   - **07 Closing** — two short paragraphs in `.measure`.
4. **Publish** with the Artifact tool: favicon `🏨` (or a subject-appropriate emoji), a one-line description, and a stable `<title>`. Report the URL.

## Rules

- **Never edit the `<style>` block** except to swap the accent hue if a different subject clearly calls for it — severity colors stay as-is (they're semantic, not decorative).
- **Content must match the brief exactly** — every number and finding already traces to a tool/script via the `audit` skill. Don't add, soften, or invent findings during rendering.
- **Both themes must work** — the template is already token-based light/dark; don't hardcode colors that break one theme.
- Wide content (tables, the sitemap) already scrolls inside its own container — keep those wrappers.
- The brief is client work-product *about* a site, not an impersonation of it — publishing as a private Artifact is fine. Do not add the client's logo/branding to imply it's their own published page.

## Redeploying

To update an already-published brief, republish the **same file path** (keeps the URL). Keep the favicon stable across redeploys.
