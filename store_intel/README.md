# WMM Store Intel — free AppMonkey-equivalent ops

Capability-parity clone of appmonkey.io built entirely on **free public
sources** (iTunes Search/Lookup API, Apple legacy RSS charts, iTunes reviews
RSS, Meta Ad Library connector slot). Zero paid APIs. All revenue numbers are
published-formula estimates (`estimate_modeled: true`), unlike closed rivals.

| AppMonkey capability | Ours | Status |
|---|---|---|
| App lookup/metadata | `engine.lookup / app_search` (iTunes API) | LIVE |
| Category top charts | `engine.top_charts / snapshot` (RSS, per-genre+storefront) | LIVE |
| Movers/exploding | `engine.movers` (oldest vs latest snapshot in the window; risers, fallers, entrants, exits) | Unit tested offline; needs ≥2 snapshots |
| Revenue estimates | `revenue.revenue_estimate` (rank power law, one flat price) | Modeled and UNCALIBRATED; never quote as fact |
| Reviews | `audit.reviews` (customer-reviews RSS) | LIVE |
| ASO audit | `audit.aso_audit` (7-point heuristic) | LIVE |
| Competitor ads (Meta) | plug token into a Meta Ad Library fetch (next) | SCOPED |
| MCP connector for Claude | `mcp_server.py` — Bearer-token, read-only, 7 tools | Not covered by the offline tests; unverified. Prefer WMM's own MCP adapter. |

## One-minute start
```powershell
cd store_intel
python engine.py lookup 324684580              # metadata
python engine.py snap 6015 top-grossing us 50  # daily snapshot (cron/scheduler this)
python engine.py movers 6015 top-grossing us 30
tok=$(python mcp_server.py issue $env:USERNAME)  # per-account connector token
python mcp_server.py serve 8899                  # POST http://127.0.0.1:8899/api/mcp
```
Then in Claude/ChatGPT: Add custom connector → `http://<host>:8899/api/mcp`,
Bearer token. Tools: app_lookup, app_search, charts_snapshot, movers,
revenue_estimate, app_reviews, aso_audit.

## Honesty rules baked in
- Modeled outputs are flagged (`estimate_modeled`) — never presented as actuals.
- Read-only tool scope; 401 without token (mirrors the appmonkey contract we REA'd).
- Movers require snapshot accumulation — the engine returns `{movers: []}`
  rather than inventing history.

## Roadmap (parity completion)
1. Meta Ad Library connector — free developer app + system-user token.
2. Signed expiring creative-image proxy (their §6 pattern).
3. Play Store pairing (ScrapingBee-free path: google-play-scraper OSS libs).
4. Cron the snapshots (Task Scheduler daily 09:00) so `movers` accrues history.

## Added in the follow-up work
- `ops_enhance.py` review topic miner (word counts, heuristic), keyword rank tracker, mover alerts, daily job.
- `nightly.py` orchestrated run (snapshots, alerts, keyword tracks, report). Play tracking was removed: there is no `play_deep` module.
- `dashboard.py` local curves page (127.0.0.1:9317).
- `signals.py` cross-signal reads. Labels are relative indexes or correlations, not market verdicts.
- `pierce.py` EXPERIMENTAL, off by default: set `STORE_INTEL_EXPERIMENTAL_SCRAPE=1` to enable. Regex page parsing; review Apple and Google terms first.
- `register_schedule.ps1` registers a Windows scheduled task when YOU run it; nothing here runs it.

## Tests (offline, no network)
```
cd store_intel
python -m unittest discover -s tests -v
```
Local-only files (never commit): `intel.db`, `keywords.db`, `alerts.json` (webhook and Telegram credentials), `watch.json`, `reports/`, `tokens.json`.
