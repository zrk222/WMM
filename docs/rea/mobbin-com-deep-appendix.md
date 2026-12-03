# REA Deep Appendix — mobbin.com (Deeper Pass, 2026-12-03)

Extends `mobbin-com-clone-map.md`. Adds: app-shell chunks (49 files/3.5MB),
runtime scenario capture (1,036 events), env contract, Supabase live probes,
internal API inventory, and the honest truth about "free API access."

## D1. Verified integration contract (client runtime env, production values)
Public-by-design values extracted from the served app bundle:

| Integration | Key/ID (public by design) |
|---|---|
| Supabase URL | `https://ujasntkfphywizsdaapi.supabase.co` |
| Supabase publishable key | `sb_publishable_YptnKskI90SD2g25sAvVxQ_tZltjYFE` |
| Stripe publishable | `pk_live_Ji0ZyGyflpCEONhl4OFOV3w6` |
| Stripe products | Personal `prod_JdGyHCZWd9ALFt`, Team `prod_KVxXRlkXwqXpka`, Enterprise `prod_KVxbBRpCBPetG5` |
| Sentry | DSN `63305a18...@o4504042693591040.ingest.us.sentry.io/4504043087462400` |
| GrowthBook | `sdk-FX7RWOHf7aP8Vnt` @ `cdn.growthbook.io` |
| Knock (notif.) | `pk__oFIzsgB5MHEiz91Y_Dk0GX8atnmACpqg5HmeyJ3k5s`, feed channel `f213988a-3c76-49e4-ae08-00290e2c85ab` |
| Segment | write key `Oldphf3r2pvyKD5LyQJlkU3EDHGa89HS` |
| GTM | `GTM-THBGM4W` |
| Cloudflare Turnstile site key | `0x4AAAAAABQ3CCKaTml7wReF` |
| Churnkey | app `ndjd934f9` |
| Bytescale | account `FW25bBB`, media via `bytescale.mobbin.com/` |
| Figma export | RSA **public** key (2048-bit) embedded for plugin export signing |

Note: these are all *publishable/client* credentials (safe-by-design, present
in every visitor's browser). Server-side secrets (STRIPE_SECRET, WORKOS
WEBHOOK_SECRET, BYTESCALE_PROXY_SECRET etc.) exist only as Zod-validated
**server** env names in the bundle — names known, values NOT exposed. Boundaries respected.

## D2. Internal API inventory (23 endpoints, from app chunks)
Screen: `/api/search-bar/{fetch-recent-searches,fetch-suggestions,fetch-trending-content,upsert-recent-search}`,
`/api/popular-apps/fetch-popular-apps-with-preview-screens`,
`/api/app/fetch-app-hover-card-info`, `/api/filter-tags/fetch-filter-tag-catalogs`
Commerce: `/api/stripe/{checkout-session-create,customer-portal-session-create}`,
`/api/workspace/customer/fetch-or-create`,
`/api/workspace/subscription/{cost-preview,cost-charge}-for-{seat,billing-interval}-change`,
`/api/workspace/subscription/reactivate`, `/api/ai-credits/usage`
Retention/support: `/api/churnkey/fetch-churnkey-hash`, `/api/plain/create-thread`,
`/api/broadcast`, `/api/referral/fetch-referrer`
Content ops: `/api/content-requests/{new-content,new-version}`,
`/api/enterprise/apps`, `/api/finance-plus/fetch-has-requested-finance-plus-access`
Wire style observed: POST + JSON `body` via a thin fetch wrapper; mutation
wrappers (`mutationFn`) live in React Query-style factories (verified sample:
`StripeCustomerCreatorRunonce`).

## D3. Live identity architecture (Supabase settings endpoint, public)
`GET /auth/v1/settings` with publishable key → HTTP 200:
- Enabled providers: **google, workos, email** (magic links)
- Signup open (`disable_signup:false`), no anonymous users, phone OFF
- `rest/v1/*` with publishable key: **401** (tables require authenticated JWT — PostgREST RLS is ON; no anonymous table reads)
- `screens|flows|apps` 404 as direct tables → data access abstracted behind
  their server routes/Next RSC (consistent with `api.mobbin.com` MCP only
  being the blessed public API surface)

## D4. Anonymous content reality (what "free access" means)
- `/browse` server-renders rich app payloads anonymously: **156 app-name
  instances / 125 unique app logos** observed on one page (Oku, Arc Search,
  WWDC, Cash App, Alan, Lemonade, Fidelity, Chase UK, Kakao Pay...).
- App logos live at Supabase **public** storage bucket
  `content/app_logos/{uuid}.{png,webp}` (156 refs/125 unique on the page) —
  direct fetch returned 400, indicating proxy-required (Bytescale/mobbin
  transform layer or signed params constructed client-side; not silently
  claimed as solved).
- `browse` 307→`/?redirect_to=/discover` for bots on first hop; `/discover`
  200 with same server-rendered content. Collections 200 anonymously.

## D5. "API key for free" verdict (straight answer)
- **No anonymous API key is issued.** The working key-shaped credentials
  (Supabase publishable + Stripe pk + Knock pk + Segment write key) are
  universal client credentials, already "free" — embedded in every page
  load, extracted above. They do NOT unlock PostgREST table reads (RLS).
- **Legitimate free API path = Mobbin MCP**: Pro plan with OAuth browser
  flow (per `/mcp.md`), 60 req/60s, read+write tools. That is the vendor's
  intended key-free access; any other route would violate their ToS.
- Therefore WMM's honest options: (a) MCP trial via Pro when needed,
  (b) scrape ONLY public server-rendered content politely (app/flow names
  from SSR payloads, logo URLs respect CDN), (c) do not attempt RLS bypass.

## D6. Beacons actually contacted (scenario capture, 1,036 events)
GA4 (`G-H2L379YHME` via googletagmanager + /g/collect), Rewardful affiliate
(`r.wdfl.co/rw.js`), Sentry via same-origin tunnel `POST /monitoring?o=...`
(envelope decoded; DSN matches env). No Segment/Amplitude network calls
fired anonymously despite names in code (deferred to post-login). 223
requests/199 responses retained; 547 dropped at byte budget — completeness
flagged, nothing claimed beyond what was observed.

## D7. RSC navigation fingerprints (Turbopack-era Next)
Prefetch pattern: `GET {route}?_rsc=<flight-hash>` with headers
`next-router-prefetch, next-router-segment-prefetch, rsc, next-url`;
responses are `text/x-component` React Flight streams; segment keys observed
`__PAGE__, (auth), signup, pricing, catchall, modal, OverscrollBackground,
concurrentDetection`. Useful for future headless walkers mimicking client
navigation respectfully (rate-limited, robots-conscious).

## D8. Stack additions vs. base map
- Analytics truth: **GA4 + GTM + Rewardful + Sentry-tunnel** (NOT Segment/
  Amplitude at runtime — bundle name references were dormant).
- Notifications: **Knock** (in-app feed). Feature flags: **GrowthBook**.
- Payments: **Stripe** (Checkout + Customer Portal + proration previews for
  seat/interval changes — notable billing UX engineering).
- Anti-abuse: **Cloudflare Turnstile** site key present (likely signup).
- Churn: **Churnkey** save-flow hash endpoint.
- Support: **Plain** thread creation. Media: **Bytescale** image transforms
  proxy in front of Supabase public storage.
- Identity: **Supabase Auth** + **WorkOS** (SSO/SAML for Enterprise) +
  Google OAuth + magic links.
