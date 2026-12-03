# Mobbin Corpus Harvester — Operating Manual

Polite, ToS-aligned harvester for Mobbin's **anonymous, server-rendered**
design references. Feeds `mobbin_corpus` tables in `intel.db`.
Full research context: `../docs/rea/mobbin-com-deep-appendix-2.md`.

---

## 60-second start

```powershell
cd C:\Users\rkatz\WMM\store_intel

# 1) One polite pass over the default route set (~40s: 4s sleep between 9 routes)
python mobbin_corpus.py harvest

# 2) Partial pass (first N routes only)
python mobbin_corpus.py harvest 4

# 3) Corpus summary
python mobbin_corpus.py stats
```

First-run output (already achieved in testing):
`179 new screens · 398 new apps · 857 new images · 0 HTTP errors`

## What it collects (and does NOT)

| Collected ✔ | Skipped ✘ (by design) |
|---|---|
| `screenId` UUIDs (mobbin_screens) | Screenshots/images themselves (never re-hosted) |
| App names (mobbin_apps) | Auth-gated pages (login required by ToS) |
| Bytescale transform-URLs, pointing at Mobbin's CDN (mobbin_images) | Any login-wall bypass attempt |

**Attribution rule:** metadata + transform-links only; content © Mobbin.
This keeps the corpus ToS-aligned: we reference, we don't republish.

## Tables

```
mobbin_screens(screen_id PK, first_seen, last_seen, source_route)
mobbin_apps(app_name PK)
mobbin_images(url PK, screen_id, first_seen)   -- screen_id nullable, enriched on detail passes
mobbin_runs(ts, routes_hit, http_errors, new_screens, new_apps, new_images)
```

## Scheduled operation (already registered pattern)

`nightly.py` runs at 09:05 daily via Task Scheduler (see
`register_schedule.ps1`). To append a Mobbin pass to the nightly job, add to
`nightly.py run()`:

```python
try:
    import mobbin_corpus
    mc = mobbin_corpus.harvest(4)   # keep runs small; rotate ROUTES weekly
    rep += f"\n\n# Mobbin corpus\n- +{mc['new_screens']} screens, +{mc['new_apps']} apps, +{mc['new_images']} imgs"
except Exception as e:
    rep += f"\n[mobbin error: {e}]"
```

Cadence guidance: 4–9 routes/day rotates the catalog gently. With the 9
default routes you touch each surface roughly 2–3×/month — enough for
trend deltas without resembling scraping volume.

## Tuneables (top of mobbin_corpus.py)

| Var | Default | Meaning |
|---|---|---|
| `SLEEP_S` | 4.0 | Seconds between route fetches. Raise if adding routes. |
| `ROUTES` | 9 curated paths | Rotation set. Swap entries to explore new surfaces. |
| `UA` | WMMResearchBot/0.1 | Honest UA string; includes research contact stub. |

Safety rails: `TIMEOUT 25s` per request · single-threaded · no JS execution ·
no cookies · gracefully tolerates individual route failures (counts them in
`http_errors` and continues).

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `http_errors` climbing, all routes fail | Mobbin serving challenge page | Wait/cool-down a day; lower cadence (raise `SLEEP_S`) |
| New screens = 0 repeatedly | Route exhausted (same SSR payload) | Rotate `ROUTES` — swap in fresh `search/apps?q=*` queries |
| Stats show 0 everything | Fresh db; run `harvest` first | `python mobbin_corpus.py harvest 4` |
| Want deeper fields (screenName/category) | Only on detail pages (login-rich) | Vendor-sanctioned: Mobbin MCP Pro trial (OAuth, 60 req/60s) — see appendix D5 |

## Where this fits in WMM intel

Mobbin corpus answers **"what do top shipped apps' UIs actually look like
right now"** — complements, never replaces:
- `store_intel` signals → download/revenue momentum per app
- `alpha_viral` → which TikTok creatives push those apps
- `mobbin_corpus` → the UX surfaces behind them (flows, screen inventory)

Combined daily briefing = rankings + viral creative + UI receipts.
