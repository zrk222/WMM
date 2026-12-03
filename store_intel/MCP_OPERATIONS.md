# WMM Full-Stack MCP — Operations Guide

**One command. Twenty-three tools. Every intelligence capability you own.**
`wmm_full.py` fronts the entire stack — store intel, viral alpha, refcorpus
corpus, ops automation, breach hygiene — as a single same-origin MCP at
`/api/mcp`, following the reference doctrine: open self-discovery, gated
execution, shown-once keys.

---

## 1. Daily driver (3 commands)

```powershell
cd C:\Users\rkatz\WMM\store_intel

# START (background, survives terminal close)
python -W ignore wmm_full.py serve 8890

# STATUS / STOP
Get-Content wmm_full.pid                     # pid
Stop-Process -Id (Get-Content wmm_full.pid)  # stop

# ENDPOINT
http://127.0.0.1:8890/api/mcp
```

If you re-boot the machine: re-run the start line (add it to Task Scheduler
alongside the 09:05 nightly for always-on).

## 2. Keys (mint once, shown once)

```powershell
python wmm_full.py issue daily-driver   # prints RAW KEY — copy it NOW
python wmm_full.py keys                 # list hints + call counts (never raw)
python wmm_full.py revoke wmm_9smP      # revoke by hint prefix
python wmm_full.py config http://127.0.0.1:8890/api/mcp   # client configs
```

Key model (reference-style): server stores only the **sha256** of your key plus
a display `hint` + `last_used` + call counter. Lose the raw key → revoke and
re-issue. `.wmm_full.key` on disk holds the active dev key (git-ignored).

## 3. Connect any AI client

All generators are served live at `GET /api/mcp` (no auth needed) or via
`python wmm_full.py config <url>`:

**Claude Desktop / any JSON-MCP client**
```json
{"mcpServers": {"wmm-intel": {
    "url": "http://127.0.0.1:8890/api/mcp",
    "headers": {"authorization": "Bearer <YOUR_WMM_KEY>"}}}}
```

**Codex (TOML)**
```toml
[mcp_servers.wmm-intel]
url = "http://127.0.0.1:8890/api/mcp"
header = ["authorization", "Bearer <YOUR_WMM_KEY>"]
```

**Smoke test from any terminal**
```powershell
$key = (Get-Content .wmm_full.key -Raw).Trim()
irm -Method POST http://127.0.0.1:8890/api/mcp -ContentType application/json `
    -Headers @{authorization="Bearer $key"} -Body '{
    "jsonrpc":"2.0","id":1,"method":"tools/call",
    "params":{"name":"app_lookup","arguments":{"app_id":"324684580"}}}'
```

## 4. The 23 tools (by domain)

| Domain | Tools |
|---|---|
| **store-intel** (7) | `app_lookup` · `app_search` · `charts_snapshot` · `movers` · `revenue_estimate` · `app_reviews` · `aso_audit` |
| **alpha** (8) | `viral_top` · `viral_hooks` · `viral_sounds` · `viral_share` · `viral_ingest` · `featuring_check` · `promo_radar` · `demand_expand` |
| **corpus** (2) | `refcorpus_harvest` · `refcorpus_stats` |
| **ops** (4) | `nightly_run` · `niche_softness` · `arbitrage_scan` · `signals_brief` |
| **hygiene** (1) | `breach_check` — live OSV point-queries |
| **meta** (1) | `health` — db tables, engine, disk, uptime |

Compose flows like:
1. `viral_ingest` → `viral_top` (fresh creatives first)
2. `movers` → `arbitrage_scan` (who's weak where you're rising)
3. `refcorpus_harvest` → then eyeball `refcorpus_stats` for UI receipts
4. End of week: `signals_brief` + `niche_softness` (Morning Brief)

## 5. RPC contract (for scripting)

- `initialize` / `tools/list` — **open, no key** (any client self-discovers)
- `tools/call` — needs `authorization: Bearer <key>`
- Batch support: send a JSON **array** of requests
- Rate limit: **600 calls / 60 s** per key (returns `-32002`)
- Errors: friendly text (`-32001` = key required); unknown tools/maldforms
  never crash the server
- GET on `/api/mcp` returns 405 + the full client-config contract

## 6. Health & hygiene

```powershell
# quick vitals via the tool itself
irm -Method POST http://127.0.0.1:8890/api/mcp -ContentType application/json `
    -Headers @{authorization="Bearer $key"} -Body '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"health","arguments":{}}}'
```
Watch: `sensor_engine` (rust preferred), `tables` (should list 10: snapshots,
viral_posts, refcorpus_*, play_history, web_pierce, iap_history,
reddit_baseline), `disk_free_gb` (>5 OK). Breach checks run at MCP level too —
pins like `requests==2.31.0` will actively flag their advisories.

## 7. Fleet rules (from the day-one doctrines)

1. **Keys never commit** — `.gitignore` covers `.wmm_full.key`,
   `mcp_full_keys.json`, `wmm_full.pid`.
2. **One key per consumer** (`issue laptop-x`, `issue claude-desktop`) —
   call counts then attribute usage per client.
3. **Rotations**: revoke-quarterly; re-issue is a 2-second ritual.
4. **Internet needed only** for tools that fetch live data (store intel,
   alpha, breach). Corpus/stats/health work offline.
5. When exposing beyond localhost: run behind
   `python -m http.server`-style reverse proxy with TLS before sharing URLs;
   the server binds 127.0.0.1 by default — deliberate.

## 8. One-file architecture (grep in 10 seconds)

```
wmm_full.py
 ├─ TOOLS[]            # 23 entries: name/domain/args contract (source of truth)
 ├─ issue_key/find_key # sha256-at-rest, hint-only display, shown-once
 ├─ call_tool()        # direct dispatch into engine/revenue/audit/alpha_*/
 │                     #   refcorpus_corpus/nightly/niche_grid/arbitrage/signals/
 │                     #   library_breaches — no copy-pasted logic, all reuse
 ├─ rpc()              # reference doctrine: open list, gated call, friendly errs
 └─ Handler            # JSON-RPC over HTTP, batch, rate-limit, key-touch
```
