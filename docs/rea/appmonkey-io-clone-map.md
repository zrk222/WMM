# REA Clone Map — appmonkey.io

Captured 2026-11-30 via REA (passive CDP inspect of `https://appmonkey.io`,
plus full bundle-text extraction of `assets/index-DUDtHLVq.js`, 1,508,757 B).
Purpose: integration research for WMM (App Store intel landscape + MCP
connector patterns). All findings are observations of a live public app's
client-side surface; nothing herein licenses reuse of its proprietary code.

## 1. Identity
- **Product**: AppMonkey — self-serve App Store intelligence: modeled
  revenue/download estimates, competitor Meta-ads surveillance, ASO audits,
  category "exploding/movers" boards.
- **Positioning (their copy)**: "Sensor Tower / AppTweak alternative".
- **AI hooks**: (a) MCP server so Claude/ChatGPT query their dataset
  (`/mcp` marketing page + `/api/mcp` endpoint); (b) "AppXray" (`/local`),
  a Claude Desktop add-on that inspects a local app/website and "reveals the
  code behind features" without uploading anything.

## 2. Build fingerprint
| Layer | Finding |
|---|---|
| Bundler | Vite (hashed `assets/index-*.[hash].js/css`, vite markers) |
| UI | React + React Router (`Link to=`), recharts (×94 refs), framer-motion, lucide icons |
| State | Redux Toolkit (RTK error codes) + TanStack-Query-style server cache (`queryKey`, `setQueryData`) |
| Payload | Single 1.5 MB JS bundle, no code-split chunks, no third-party JS |
| Fonts | Self-hosted Geist, DM Sans, IBM Plex Mono (hashed woff2) |
| Sourcemaps | **None** shipped (no sourceMappingURL, no .map) |

## 3. Route map (client)
Core: `/` · `/exploding` (`?metric=revenue&days=30&platform=ios`) · `/board` ·
`/ads` · `/movers` · `/studio` · `/screens/ux` · `/mcp` · `/local` (AppXray) ·
`/assistant` · `/dashboard` · `/upgrade` · `/login` · `/register`
Content: `/apps/ios/{storefront-app-id}` · `/ads/model/ios/{id}` ·
`/categories/{slug}` (drama, habit, sleep, period, budget, …) · `/help`,
`/terms`, `/privacy`

## 4. API surface (observed / bundle-referenced)
- `GET /api/v1/ads/creatives/{id}/image?expires=…&signature=…` — signed,
  expiring creative-image proxy (IDs seen: 20667, 17612, 29675, …)
- `POST /api/v1/agent/chat` — assistant endpoint (only method-marked call)
- `/api/v1` — axios baseURL fragment
- `/api/mcp` — MCP connector endpoint (GET+POST referenced)
- `GET /api/v1/market/admin/documents/${id}` — admin documents
- Auth: `/api/v1/auth/google/redirect` (Google OAuth flow)

## 5. Storage & session
- localStorage: **`appmonkey.token`** (auth bearer), **`appmonkey.exit.asked`**
- Copy states browser storage is intentionally minimal ("only what keeps you
  signed in"); capture-time scans found no other keys
- Cookie writer helper (axios-style) for session plumbinng

## 6. Patterns worth cloning for WMM
1. **Signed expiring asset URLs** for crawled creatives (protects bandwidth).
2. **MCP-first distribution**: server speaks MCP so LLM clients are native
   users — cheapest integration wedge; pairs with a `/mcp` landing page.
3. **Storefront-scoped routing** (`/apps/ios/{id}` mirroring Apple storefront
   ids) → per-country SEO pages.
4. **Category-movers SEO farm** (habit/sleep/period/budget pages with 30-day
   deltas) — long-tail query magnets.
5. **Thin local agent** (AppXray) that analyzes on-device — "nothing is
   uploaded" privacy stance as differentiator.

## 7. Coverage & gaps
- `policy_filtered`/`attach_limited` sections: console, websocket, live
  network transaction bodies — API verbs beyond the five above are inferred
  from bundle text only.
- Full application-graph pass (`rea_analyze_javascript_application`) hit the
  MCP client transport deadline on the 1.5 MB single-line bundle; deferred.
  Route/endpoint inventory above is bundle-text-verified.

## 8. Addendum — MCP connection contract (public docs page /mcp)
- Endpoint: https://appmonkey.io/api/mcp (transport mentioned: **sse** —
  Streamable-HTTP/SSE MCP; POST without token → 401; GET → 405)
- Enrollment: sign in to AppMonkey → add custom connector in Claude/ChatGPT
  ("Connectors, Add custom connector", paste the URL); each account gets its
  own connector token (dashboard-issued, pairs with localStorage
  `appmonkey.token` convention)
- Scope: "connected assistant can only **read** AppMonkey data" — read-only
  tool surface (revenue, downloads, competitors, ads queries)
- WMM replication recipe: token-per-account MCP endpoint, read-only toolset,
  custom-connector onboarding page as distribution funnel.
- Deferred pending credentials: full tools/list enumeration requires a live
  account token (401 otherwise).
