# Store intel in WMM

Read-only App Store intelligence inside WMM: chart snapshots, keyword ranks,
review topics and an ASO checklist, scoped to one app workspace, plus the
research-feed sections that carry this data into a saved `MARKET_RESEARCH`
packet. Public Apple endpoints only. No credential, no publication, no spend,
and no new hosted service.

## What this branch adds

| File | Purpose |
|---|---|
| `mission_control/migrations/0010_store_intel.sql` | Three tables keyed to `apps(id)`: snapshots, keyword ranks, review runs |
| `mission_control/store_intel_contract.py` | Pure rules: input validation, chart and review reduction, mover diff, topic mining, ASO checklist, modeled revenue |
| `mission_control/store_intel_transport.py` | Fixed `itunes.apple.com` lookup, search, chart and review URLs through `providers.read_json`; every part validated first |
| `mission_control/store_intel_store.py` | `StoreIntel`: per-app snapshot, movers, keyword tracking, review topics, ASO audit, modeled revenue, 100k row bound |
| `mission_control/market_research.py` | Seven optional snapshot sections: `charts`, `pricing`, `niche_grid`, `alpha_feed`, `arbitrage`, `review_topics`, `corpus`, each bounded and source-cited |
| `mission_control/schema_types.py` | Row types for the three tables |
| `store_intel/` | Agent-side packet builders (`market_packet.py`, `feed_packets.py`, `experiment_draft.py`); no network, no database |

## Boundaries kept

- **WMM core never fetches for itself.** The store reads Apple's public JSON on
  an explicit call, the same way the other provider transports do, and writes
  only into the app's own workspace database.
- **Modeled stays modeled.** Revenue and download figures are a rank-based
  model, flagged `estimate_modeled`, with the formula in the payload. Review
  topics count words and do not read sentiment. The ASO result is a public
  metadata checklist, not Apple policy approval and not a rank prediction.
- **Bounded.** Snapshot history stops at 100,000 rows and asks for a prune;
  every section has a row cap; every source is cited by ID.
- **No operational files.** No database, cache, credential or captured corpus
  content is committed.

## Not included

- **Collectors.** The chart and review fetchers, price-page parsers, review
  miners, keyword trackers and the standalone MCP server are not in WMM. They
  stay where they are run, and the packet builders accept their output.
- **Page scraping.** The experimental regex page-parsing path is excluded: it
  was never cleared against Apple's and Google's terms.
- **Grants-gated HTTP/MCP exposure.** Making store intel callable as an
  operation needs `server.py` routes, `operation_catalog.py` entries, a
  documented operation row, architecture-gate references, agent-grant scopes,
  generated schema types and export/import wiring. That adds a new
  external-read effect to the catalog, so it is an owner decision, not a
  code-completion step.

## Known limits found while checking the live endpoints (2026-12-12)

- **Review mining has no usable source right now.** Apple's customer-reviews RSS
  (`/rss/customerreviews/id=<id>/sortby=mostrecent/json`) answers 200 but returns
  zero entries for every app tried, including Facebook and Oura. `review_topics`
  therefore stores an empty sample and reports it honestly. The code path is
  tested offline; treat review topics as not usable until a source is chosen.
- **Movers need two dated snapshots.** A fresh workspace reports
  `movers: []` with a note until snapshots accumulate, by design.
- **Chart feeds are the legacy Apple RSS charts.** They answered normally today,
  but Apple has retired RSS surfaces before; if the feed goes, `snapshot` raises
  `Invalid` rather than inventing history.

## Verification

Offline, Python 3.11: `tests/test_store_intel.py` (18),
`tests/test_market_research_feed_sections.py` (3),
`store_intel/tests/` (18). `check_layering`, `check_distribution`, `ruff check`
and `ruff format --check` clean. The full `--profile core` suite and the CI
matrix have not been run from a clean checkout on this branch.
