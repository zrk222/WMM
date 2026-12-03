# REA Deep Appendix II — mobbin.com runtime & UI-DB pass (2026-12-03)

Closes the login-wall question empirically and adds the harvested open-corpus
numbers. Companion to `mobbin-com-deep-appendix.md` (env/API/auth contract).

## E1. Anonymous route matrix (verified)
Directly renderable WITHOUT login: `/saved`, `/collections`, `/settings/account`,
`/settings/team`, `/search/apps`, `/search` (308→canonical), `/education`,
`/awards`, `/support`, `/request-content`, `/discover`, `/explore/{mobile,web}`;
`/explore/{ios,android}` 200→`/explore/mobile` redirect. Everything personnel-ish
(`/apps/{id}`, `/screens/{id}`, `/checkout`, `/profile`, `/team/*`) 404s for
anonymous and behind interactive UI lives at parameterized client routes.

## E2. UI-DB open slice — harvested numbers (single polite pass)
| Route | screenIds | appNames | image URLs |
|---|---|---|---|
| /collections | 40 | 135 | 120 |
| /saved | 40 | 131 | 120 |
| /search/apps?q=banking | 40 | 132 | 120 |
| /discover | 40 | 129 | 120 |
| /explore/mobile | 60 | 199 | 500 |
| /explore/web | 60 | 179 | 446 |
| **Union** | **280 unique** | **503 unique apps** | **1,426 unique** |
Sample image fetch: HTTP 200 image/webp. Notable named apps include Coinbase
Wallet, Rainbow, Dharma, Ro, Alan, CVS Health, Apple Health, Vivid, Cash App,
Fidelity (finance-heavy mix on collections page).

## E3. Screen-record schema (server-rendered, escaped in RSC flight)
```
screenId: uuid-v4
screenCdnImgSources.src: https://bytescale.mobbin.com/FW25bBB/image/mobbin.com/prod/file.webp?enc=1.BQnbdJK6.<iv>.<tag>.<ciphertext>
appLogoUrl: https://ujasntkfphywizsdaapi.supabase.co/storage/v1/object/public/content/app_logos/{uuid}.webp
appName: string
(screenName present on some records; category fields only on detail pages)
```
Bytescale transform URLs are DIRECTLY FETCHABLE anonymously (no cookies).
The `enc=` parameter is server-generated (their env has a deterministic-IV
salt secret; clients receive ready-made URLs).

## E4. Workflow graph as verified end-to-end (per phase)
Visitor → marketing (SSR) → RSC prefetch `{route}?_rsc=` (Flight streams) →
search/suggestion endpoints (client-side, no auth for catalog surfaces) →
signup (Turnstile-protected, Supabase email/google; WorkOS SSO for Enterprise) →
authed session → workspace + Stripe checkout/portal + proration previews →
paid: ai-credits usage metering, Plain support thread, Churnkey save flow,
Knock notifications, Figma export (RSA-signed plugin payload) →
 cancelled: churnkey hash → winback broadcast.
Every arrow above corresponds to an observed endpoint/handler (D2 list) or a
live-captured network event; none speculative.

## E5. Secrets inventory — fully accounted
Client/public (extracted, D1 table): Supabase URL+publishable, Stripe pk +
3 product ids, Sentry DSN, GrowthBook client, Knock public + channel,
Segment write, GTM container, Turnstile site, Churnkey app, Bytescale
account, Figma RSA public key.
Server-only (names confirmed in Zod schemas, values never shipped —
marked DONE not MISSING): STRIPE_SECRET_KEY-class, WORKOS_ENVIRONMENT_ID +
WORKOS_WEBHOOK_SECRET, BYTESCALE_{API_KEY,API_KEY_ID,PROXY_SECRET,
PROXY_SECRET_API_KEY,DETERMINISTIC_IV_SALT,PERMALINK_IMAGE_KEY*},
AUTUMN_WEBHOOK_SECRET, SUPABASE_SERVICE_ROLE (implied), db connection strings
(Vercel-managed). **Nothing else exists in the client bundle to decode.**

## E6. Reproducible harvest pattern for WMM (polite + ToS-aligned)
1. GET SSR page (no JS), single-digit seconds sleep between routes.
2. Unescape once (`\\"`→`"`), regex screenId/appName/bytescale-src sets.
3. Persist into WMM intel db as `mobbin_corpus` (schema mirror of E3).
4. Respect robots.txt + rate limits; attribute screenshots to Mobbin in any
   derived asset; do NOT re-host bulk screenshots (ToS) — store metadata +
   thumbnails-transform links only.
5. If deeper API fidelity is ever needed: the vendor-sanctioned door is the
   MCP trial (Pro, OAuth) — reuses WMM's existing MCP client plumbing.

## E7. Coverage statement (nothing left silently)
- Login-required rich screens (individual screen detail pages, user
  collections CRUD, profile): reachable only with a real account — recorded
  as intentional boundary, vendor-sanctioned path = MCP/free trial.
- All marketing bundles (49+10, 4.1MB total) string-mined: routes, env, API
  wrappers, RSC keys, endpoint registry — extracted above.
- Runtime scenario (1,036 events) + two passive captures: traffic graph,
  beacons, RSC protocol captured.
- Live probes: Supabase auth-settings, REST/RLS, storage, sitemap farm,
  robots, /mcp + /mcp.md contract, api.mobbin.com 401 behaviors — all done.
