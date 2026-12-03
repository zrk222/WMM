# Store intel in WMM (Phase 1) and standalone MCP: spec

## Scope (Rick, Dec 3 09:07-09:09)
WMM-first. No spend. Play scraping and pierce.py dropped. Modeled revenue stays labeled "modeled" and out of UI or marketing claims. Nothing here is deployed or pushed. docs/rea rewording is out until Rick asks.

## Set 1: WMM integration (branch store-intel-hardening, 2 local commits on monkey-app)
- migrations/0004_store_intel.sql: three tables keyed to apps(id), per-app scoping.
- store_intel_contract.py: pure rules (ids, bounds, movers, topics, ASO audit, revenue model).
- store_intel_transport.py: fixed Apple iTunes/RSS URLs through providers.read_json, validated parts only.
- store_intel_store.py: StoreIntel (snapshot, movers, track_keyword, review_topics, aso_audit, revenue_model), 100k row bound, unknown app writes nothing.
- tests/test_store_intel.py: 18 offline fixture tests. store-intel-v1.ssat.yaml.
- Removed from tracking: store_intel/intel.db, __pycache__/*.pyc, register_schedule.ps1, pierce.py (AGENTS.md: never commit operational databases; distribution gate flags them). Legacy store_intel/*.py is not wired into WMM.
- tools/maintained_files.txt: +3 modules (tests not enrolled: enrolment demands annotations on tests).

### Verified locally (Python 3.11)
tests.test_store_intel, test_migrations, test_architecture_gates, test_check_distribution, test_distribution pass; check_layering ok; check_distribution passes; ruff 0.14.10 check+format clean; pyright 1.1.407 clean on the 3 modules; new-public-annotations ok.
### Not verified (needs the write agent)
Full tools/test.py suite (profile gaps: MCP test package, keyring), check_complexity (needs tooling), CI.

### Phase 2 (not built): grants-gated HTTP/MCP exposure
Needs server.py routes (growth-review pattern), operation_catalog.py OPERATIONS entries, docs/operation-catalog.md rows, test references (architecture gate), agent-grants scopes, generated schema types, and Store export/import wiring (store.py ~223) if tables should export. Run the full gate suite.

## Set 2: standalone internal MCP (mob-ui-priv, store_intel_mcp tarball)
See docs/RUNBOOK in the tarball. 9 tools, no Play, no pierce. 31 offline tests pass, local server smoke test passed, live iTunes/RSS run worked. Auth: env tokens (sha256), expiry, constant-time compare, per-token rate limit in DB. Alerts creds in env. watch.example.json: WizeMe, SUDHI, PepGauge with null store ids.

## Hosting answer (free only)
- Vercel Hobby: fits stateless MCP functions plus one daily cron (once/day, +-59 min slack, 300s max duration; vercel.json sets 60s). No persistent disk, so sqlite does not work there.
- Store: free Turso (100 DBs, 5 GB, 500M rows read, 10M written/month) via TursoStore.
- Deploy steps: create Turso db and token; `vercel link`; set env STORE_INTEL_TOKENS, TURSO_URL, TURSO_AUTH_TOKEN (and alert creds); `vercel deploy`; call tools with a bearer token. Needs Rick's OK first.
- Codex is an MCP client, not a persistent host.
- PC-local fallback: sqlite + `python -m store_intel.server`, nightly via Task Scheduler. Zero spend.
- Untested: the Vercel deploy itself, Turso on a live db (only a fake HTTP layer).
Sources: vercel.com/docs/schedules/cron-jobs/usage-and-pricing, vercel.com/docs/functions/limitations, turso.tech/pricing, docs.turso.tech/sdk/http/reference.
