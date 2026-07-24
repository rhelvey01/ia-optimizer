# Archived: live BFS crawler (M2)

This directory holds the live site-scanning layer built in M2, archived on
2026-07-23 when the input model changed: **scan data now arrives as a provided
CSV of a site scan** rather than being produced by a live crawl. The code is
kept here (not deleted) so it can be restored if live crawling is wanted again.

## What's here

- `crawler.py` — BFS site crawler: robots.txt honoring, sitemap parsing, orphan
  detection, template clustering, template-representative sampling. Wrote
  `runs/{domain}/crawl.json`.
- `fetch_driver.py` — pluggable fetch driver with the escalation ladder
  (local Playwright default → ScrapingBee basic → js; premium opt-in only).
- `extract.py` — deterministic per-page fact extraction matching
  `schema/findings.schema.json`'s `facts` definition, plus URL normalization.
- `test_crawl.py` — unit tests for the three modules above.

## To restore

1. Move the three service modules back into the package:
   `mv archive/crawler/{crawler,fetch_driver,extract}.py ux_agent/services/`
   and `mv archive/crawler/test_crawl.py tests/`.
2. In `server.py`, re-add `from ux_agent.services.crawler import crawl as run_crawl`,
   the `DEFAULT_CRAWL_MAX_PAGES` / `DEFAULT_SAMPLE_SIZE` constants, and the
   `crawl` tool (see git history for the exact block that was removed).
3. `python3 -m playwright install chromium` if the browser cache is stale.

The `findings.schema.json` contract in `schema/` was intentionally left in place —
it's the output target and the CSV-based pipeline maps into it.
