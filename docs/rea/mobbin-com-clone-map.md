# REA Clone Map — mobbin.com

Captured 2026-12-03 via REA (passive CDP inspect of https://mobbin.com/, 472KB
capture + 10 marketing-bundle downloads totaling 671KB analyzed) plus direct
fetches of `/robots.txt`, `/sitemap.xml`, `/index.md`, `/mcp`, `/mcp.md`,
and anonymous probes of `api.mobbin.com/mcp`.
All findings are observations of a live public site's client-facing surface;
nothing herein licenses reuse of proprietary assets.

## 1. Identity
- **Product**: Mobbin — searchable library of real mobile/web screens, flows,
  and website sections for designers, developers, and AI agents.
- Title: "Mobbin ‑ UI & UX design inspiration for mobile & web apps".
- New pillar: **Mobbin MCP** — paid AI-agent access to the design library.
- Sister properties: careers.mobbin.com, merch.mobbin.com; YouTube/X presences.

## 2. Build fingerprint
| Layer | Finding |
|---|---|
| Framework | Next.js App Router (`/_next/static/immutable/chunks/...`) |
| Bundler | **Turbopack** (`turbopack-1g5dsmd51hj9s.js`) |
| Host | Vercel (`&dpl=dpl_6eXzec2jESakxya7TNNmhvkK3KyS`) |
| Asset prefix | `/mobbin-marketing-pages/` on all marketing statics |
| CMS | Sanity (`cdn.sanity.io/images/7b5292cr/production/...`) |
| Images | Next `/_next/image` optimizer, AVIF-first (53/70), webp posters |
| Fonts | Self-hosted MSaansVF woff2 |
| Analytics | Segment + Amplitude (names referenced in bundles) |
| Sourcemaps | **None** shipped (all `source_map_url: null`) |

## 3. Route map
Marketing: `/` · `/blog` · `/changelog` · `/colors` (+`/colors/meaning/{slug}`
farm) · `/customers` (+`/customers/cursor|okx|sanctum`) · `/discover` ·
`/explore` · `/finance` · `/glossary` · `/pricing` · `/mcp` (+`/mcp/clients/{overview,claude-code-cli,codex-app,figma,grok-bot,v0}`)
Comparison SEO farm (`/compare/`): best-design-mcps, best-mobbin-alternatives,
dribbble-alternatives, mobbin-vs-{baymard,11-fs-pulse,awwwards,behance,
figma-community,page-flows,pinterest,refero}, mobbin-mcp-vs-{figma-mcp,
pasting-screenshots}, mobbin-finance-vs-fintech-insights
Legal: `/privacy` `/terms` `/copyright` `/acceptable-use` `/cookie`
Auth: `/login` `/signup`
Surfaces: `/index.md`, `/mcp.md` (markdown representations of key pages)
App/付content: `/browse`-family lives behind login (client-rendered; not in
marketing sitemap)

## 4. API surface
- `https://api.mobbin.com/mcp` — MCP endpoint, **Streamable HTTP**, OAuth via
  browser flow (no manual API key), plans Pro/Team/Enterprise, **60 req/60s
  per user**. Anonymous GET+POST → 401 (verified live).
- Marketing-site API calls: none observed at rest (network capture was
  attach-limited); marketing pages are server-rendered.
- MCP Apps interactive galleries supported in ChatGPT, Claude Desktop/Web,
  Codex app.

### MCP tool contract (public via /mcp.md)
Read/search: `search_screens` (state/pattern e.g. login, paywall, empty
state), `search_flows` (ordered multi-step: onboarding, checkout,
identity verification, cancellation), `search_sections` (heroes, pricing,
testimonials, nav, footers).
Saved/write: `list_collections`, `get_collection_contents`,
`create_collection`, `save_content`, `add_comment`.
Result shape: screen images, product names, flow/section context, links back
to Mobbin; agents instructed to preserve product name + URL.

## 5. Storage & session
- Capture-time storage scans empty (keys feature disabled); login/signup
  pages are the session boundary. No cookies/plist surface visible anonymously.

## 6. Marketing/SEO architecture worth cloning for WMM
1. **Markdown twins** (`/index.md`, `/mcp.md`): every key page ships a
   structured-markdown twin with title/description/canonical — llms.txt-era
   agent-SEO. Cheap to build, directly serves AI-agent discovery.
2. **Client-route comparison farm**: 13 `/compare/x-vs-y` pages, daily
   changefreq, targeting "best X alternatives" queries — same playbook as
   AppMonkey's category farm but head-to-head oriented.
3. **Colors dictionary farm**: `/colors/meaning/{slug}` at industrial scale
   (hundreds of slugs in sitemap, daily freshness) — programmatic SEO.
4. **MCP as paid plan feature** with OAuth-not-API-key onboarding and
   interactive galleries — the wedge AppMonkey validated, executed deeper
   (write-back tools: collections/save/comments, not just read).
5. **Rate-limit transparency** (60/60s published in docs) as trust signal.
6. `robots/sitemap` daily changefreq on essentially everything.

## 7. WMM cloning decision matrix
| Mobbin capability | Clone into WMM? | Where |
|---|---|---|
| Markdown page twins | YES — add `/index.md` + `/mcp.md` style twins for store-intel endpoints | fast win |
| Comparison farm | YES — "WMM vs AppMonkey/SensorTower-style tools" pages | content sprint |
| MCP server (OAuth, write tools) | PARTIAL — ours exists (token model); consider adding `save_content`-style write-back later | store_intel/mcp_server.py |
| Interactive galleries in MCP clients | DEFERRED — depends on MCP Apps adoption | — |
| Colors dictionary farm | NO — outside WMM domain | — |
| AVIF-first image pipeline | OPTIONAL when WMM ships imagery | infra |

## 8. Gaps & honesty notes (nothing silently missed)
- **Login-walled app** (`/browse` family, collections, api.mobbin.com
  non-MCP endpoints) requires an authenticated session — enumerable only
  with user credentials; marked out-of-scope, not silently skipped.
- Network transactions: capture was `attach_limited`/`policy_filtered`
  (REA collection-config artifact), so marketing-page runtime API calls,
  websocket usage, and third-party beacons beyond Segment/Amplitude names
  were not observable. No speculative endpoint invention done.
- Script bodies were not inlined in the capture; the 10 downloaded bundles
  (671KB) contained only partner/public URLs — no internal API paths —
  consistent with server-component data fetching on the marketing pages.
- No service workers, no websockets, no sourcemaps anywhere observed.

## 9. Verification appendix
- `api.mobbin.com/mcp` anonymous: GET 401, POST 401 (observed 2026-12-03).
- `/index.md` HTTP 200, 4,476 bytes; `/mcp.md` HTTP 200, 5,338 bytes.
- Sitemap changefreq: daily; comparison farm + legal + colors enumerated.
- Vercel dpl id and Sanity dataset id recorded above (public in HTML).
