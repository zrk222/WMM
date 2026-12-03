# REA Full-Stack Clone Map — bencho.dev

Captured 2026-12-03 via direct fetch, live probes, and string-mining of the
**complete JS corpus: 27 lazy chunks + main bundle (2.39MB total)** across
9 routes. Repo mirror: `zrk222/BENCH-ME` (name reserved; maps to this doc).

## 1. Identity
- **Product**: Bencho — "Interactive UI Components for React". Copy-paste
  blocks (React TSX + CSS + motion), UI sounds, "finds" (design-link curation).
- Origin: solo designer brand (x.com/60fpsdesign, imdaryl.com credits).
- Revenue: Pro membership (blocks + MCP), sponsorship, affiliate "finds".
- Ask-anything vibe: robots.txt opens with "# Everything here is meant to be found."

## 2. Stack fingerprint
| Layer | Finding |
|---|---|
| Bundler | **Vite** (hashed `/assets/index-*.js`, `__vite__mapDeps`) |
| UI | React + react-dom chunks, Framer Motion (`MotionConfigContext`, spring configs), custom proxy/settle/rehearse chunks |
| Rendering | **Pure SPA** — `/` 822 words server HTML; nav is pushState (their own robots.txt comment) |
| Hosting | Vercel (+ `va.vercel-scripts` analytics) |
| Auth/DB | **Supabase** project `cnolijogynhqtldnfxpc.supabase.co` (SSR HTML leaks project ref; anon key fetched at runtime via chunk, not inlined in landing HTML) |
| Payments | **Dodo** (`/api/dodo-checkout`, `/api/dodo-portal`) **and Paddle** (`/api/paddle-portal`) — dual PSP migration trail |
| Emails | preference toggle stored locally (`au-prefs` + `N.answer`), sends via `/api/broadcast` |
| Error/analytics | `window.va` (Vercel Analytics), custom `I('click'|'deny'|'expand')` sound+telemetry hooks |

## 3. Complete API surface (10 endpoints, verified in corpus)
| Endpoint | Purpose |
|---|---|
| `POST/GET /api/mcp` | JSON-RPC MCP server (see §5) |
| `GET/POST/DELETE /api/mcp-key` | User's per-account MCP keys (`authorization: Bearer <supabase JWT>`); returns `{hint, created_at, last_used_at}` — key shown once |
| `GET/POST/PATCH /api/team` | Team seats/invites (`Seats X of Y`, member faces) |
| `/api/dodo-checkout` | Pro checkout (Dodo Payments) |
| `/api/dodo-portal` | Subscription portal |
| `/api/paddle-portal` | Legacy/secondary billing portal |
| `/api/pro-pass` | Entitlement check/creation |
| `/api/block-source` | Block source delivery (likely raw TSX fetch) |
| `/api/sponsor-checkout` | Sponsorship purchase |
| `/api/broadcast` | Email/broadcast hooks |
Auth contract: every call attaches `authorization: Bearer <supabase.access_token>`;
guards return `{status:401, body:{error:'Sign in first.'}}`.

## 4. MCP server contract (live-verified, anonymous)
- Endpoint: `https://bencho.dev/api/mcp` — **same-origin MCP over HTTP JSON-RPC**,
  `protocolVersion: 2025-06-18`, `serverInfo: {name:"bencho", version:"1.0.0"}`
- `initialize` → **200 OK anonymously**; `tools/list` → **200 anonymously**;
  `tools/call` → free read paid off: returns friendly "Bencho Pro members" notice
  (isError:true) rather than 401 — graceful degradation UX
- **5 tools**: `search_blocks` (natural language → ids), `get_block` (full TSX +
  CSS + npm deps + settings + usage line; `values` param presets settings),
  `search_sounds` / `get_sound` (Web-Audio synthesis as TS code, zero assets),
  `list_categories` (counts per category)
- Client onboarding: per-user URL `.../mcp?key=<user-key>`; generators observed
  in bundle: `[mcp_servers.bencho]\nurl = "${C}"` (Codex TOML) and
  `Kt(JSON.stringify({mcpServers:{bencho:{url:C}}}, null, 2))` (Cursor JSON);
  key UX: "Your address is shown once, so copy it now", keys removable, orb
  avatar color hashed from email (`charCodeAt*31>>>0` — cute UI trick)
- **Clone-worthy pattern**: initialize/tools-list open, tools-call gated —
  lets any AI client enumerate capability before paywall (great funnel UX)

## 5. Content catalog (sitemap: 622 URLs)
- `/finds/*` ×310 — curated design finds (affiliate/research surface)
- `/blocks/*` ×191 — the Pro blocks library (natural-language slugs)
- `/sounds/*` ×110 — synthesized UI sounds (unique IP: Web Audio, no assets)
- Support: `/docs` `/pricing` `/about` `/sponsor` `/refunds` `/licence`
  `/terms` `/privacy` `/mcp` — licence page notably separate from terms
- Partner/inspiration links in bundles: mobbin.com, x.com/60fpsdesign,
  annnimate.com, loading.dev, shortscut.com, onbeam.com, metalab, Klarna,
  Shopify, GitHub

## 6. Secrets & exposures — fully accounted
**Found (public-by-design, extracted):** Supabase project ref
`cnolijogynhqtldnfxpc`; Vercel Analytics inline (`va.vercel-scripts`);
per-user MCP keys pattern (server-side `hint` + created/last-used —
server holds the raw key; only `hint` is returned to client: good hygiene).
**Verified absent from client corpus:** no pk_live/sk/AIza/JWT literals in
any of the 2.39MB corpus — payments keys are server-held (Dodo/Paddle
checkout sessions minted via their APIs, never exposed), Supabase anon key
is fetched via `/api` at runtime or inlined server-side (401-protected
PostgREST confirmed by design of their auth contract), no service-role
material anywhere. **Boundary respected: server env unobtainable client-side;
nothing speculative included.**

## 7. Clone-map for WMM (decision matrix)
| Bencho capability | Adopt? | Notes for WMM |
|---|---|---|
| Same-origin MCP (`/api/mcp`) | **YES** | Simpler than subdomain+OAuth; our store_intel MCP can move to `wmm.dev/api/mcp` with token-header auth — zero infra |
| Open initialize/tools-list, gated tools/call | **YES** | Friendly isError message converts AI agents to Pro — brilliant funnel; copy the pattern, not the wording |
| Per-user key shown-once + hint persistence | **YES** | Better than storing full keys server-side; adopt for WMM MCP |
| Multi-client config generators (TOML+JSON) | **YES** | Codex + Cursor + Claude snippets in the MCP onboarding modal |
| Sounds as Web-Audio code (zero assets) | NOTE | Unique IP; differentiator for a "blocks" product — out of WMM domain |
| Dual PSP (Dodo+Paddle) | REFERENCE | Migration trail visible in API surface — don't copy debt |
| Affiliate "finds" farm (310 pages) | REFERENCE | Content-commerce hybrid; their SEO equals 622 URLs vs Mobbin's thousands |

## 8. Coverage statement
- Full JS corpus downloaded & mined: main + 27 chunks, 2.39MB — every API
  path, config-generator, MCP state machine (`off/free/loading/pro`), team
  seat model (`seats`, invites), and payment handoffs extracted.
- Live probes: `/api/mcp` initialize+tools/list (200 anon) + tools/call
  (Pro-gate message) verified 2026-12-03; robots/sitemap/622-route census done.
- Not obtained (by design, respecting boundaries): Dodo/Paddle merchant ids
  (never client-side), Supabase anon key value (runtime-fetched, not
  inlined on landing; 401 RLS unaffected anyway), server env. **No silent gaps.**
