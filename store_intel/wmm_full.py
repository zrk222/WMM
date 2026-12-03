#!/usr/bin/env python3
"""wmm_full.py — WMM full-stack MCP for daily internal use.

One server, every WMM intelligence capability, JSON-RPC 2.0 over HTTP at
/api/mcp. Follows the reference doctrine (docs/rea/reference-dev-clone-map.md):
  - initialize + tools/list open (self-discovery for any AI client)
  - tools/call gated by bearer key (shown once, hint persisted)
  - per-user keys with hint + last_used tracking
  - multi-client config generators (Claude JSON / Codex TOML / Cursor JSON)

Capability domains (22 tools):
  store-intel : lookup, search, charts, movers, revenue, reviews, aso
  alpha       : viral top/hooks/sounds/share, reddit spikes, featuring,
                tiktok velocity, promo radar, autocomplete demand
  corpus      : refcorpus harvest + stats
  ops         : nightly run, niche grid, arbitrage, signals brief
  hygiene     : library breach check
  meta        : health, keys, config generators

Run:
  python wmm_full.py serve 8890
  python wmm_full.py issue <label>          # mint a key (prints ONCE)
  python wmm_full.py keys                   # list hints only
  python wmm_full.py revoke <hint-prefix>
"""
from __future__ import annotations

import base64
import datetime
import hashlib
import json
import os
import pathlib
import secrets
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
# WORKDIR insurance: spawns from any cwd still resolve sibling modules
os.chdir(HERE)

DB_PATH = HERE / "intel.db"
KEYS_PATH = HERE / "mcp_full_keys.json"
PROTOCOL = "2025-06-18"
RATE_LIMIT = 600          # calls / window
RATE_WINDOW_S = 60

# ---------------------------------------------------------------- registry
def _lazy(mod, fn):
    def call(**kw):
        import importlib
        m = importlib.import_module(mod)
        return getattr(m, fn)(**kw) if kw else getattr(m, fn)()
    return call

TOOLS = [
    # ---- store intel ----
    dict(name="app_lookup", domain="store-intel", readonly=True,
         description="Full App Store metadata for an app id (ratings, pricing, seller, IAP hints)",
         args={"app_id": "string*", "country": "string=us"}),
    dict(name="app_search", domain="store-intel", readonly=True,
         description="Search the App Store; returns ranked candidate apps",
         args={"term": "string*", "limit": "int=8"}),
    dict(name="charts_snapshot", domain="store-intel", readonly=True,
         description="Persist + return a top-free/paid/grossing chart for a category",
         args={"category": "string=6015", "feed": "enum[top-free,top-paid,top-grossing]=top-grossing",
               "storefront": "string=us", "num": "int=50"}),
    dict(name="movers", domain="store-intel", readonly=True,
         description="Rank movers between snapshot window and latest chart",
         args={"category": "string=6015", "feed": "string=top-grossing",
               "storefront": "string=us", "days": "int=30"}),
    dict(name="revenue_estimate", domain="store-intel", readonly=True,
         description="MODELED revenue/downloads from rank list (transparent formula)",
         args={"ranks": "array[{app_id,rank}]*", "price_tier_usd": "number=9.99",
               "storefront": "string=us"}),
    dict(name="app_reviews", domain="store-intel", readonly=True,
         description="Latest public customer reviews (iTunes RSS)",
         args={"app_id": "string*", "limit": "int=20"}),
    dict(name="aso_audit", domain="store-intel", readonly=True,
         description="Metadata hygiene audit from public listing (7-point heuristic)",
         args={"app_id": "string*"}),

    # ---- alpha ----
    dict(name="viral_top", domain="alpha", readonly=True,
         description="Freshest SpyTok outlier TikToks (virality multiplier sorted)",
         args={"hours": "int=48", "limit": "int=10"}),
    dict(name="viral_hooks", domain="alpha", readonly=True,
         description="Hook-phrase frequency across viral posts — what openings win now",
         args={"limit": "int=15"}),
    dict(name="viral_sounds", domain="alpha", readonly=True,
         description="Clustered TikTok sounds by reuse + avg views (meme-audio alpha)",
         args={"limit": "int=10"}),
    dict(name="viral_share", domain="alpha", readonly=True,
         description="Highest share-rate creatives (forwarding-intent formats)",
         args={"limit": "int=10"}),
    dict(name="viral_ingest", domain="alpha", readonly=True,
         description="One polite SpyTok cursor-walk (2s/page) refreshing viral_posts",
         args={"pages": "int=3"}),
    dict(name="featuring_check", domain="alpha", readonly=True,
         description="Detect App Store featuring badges (Editors' Choice etc.) for an app",
         args={"app_id": "string*", "storefront": "string=us"}),
    dict(name="promo_radar", domain="alpha", readonly=True,
         description="Diff IAP ladders vs stored baselines; fire PRICE_DROP/RAISE/NEW_SKU",
         args={"app_ids": "array[string]*"}),
    dict(name="demand_expand", domain="alpha", readonly=True,
         description="Autocomplete-demand expansion of seed terms with competition scores",
         args={"seeds": "array[string]*", "storefront": "string=us"}),

    # ---- corpus ----
    dict(name="refcorpus_harvest", domain="corpus", readonly=True,
         description="One polite refcorpus SSR harvest (screens/apps/image-links, metadata only)",
         args={"routes": "int=9"}),
    dict(name="refcorpus_stats", domain="corpus", readonly=True,
         description="Corpus summary: screens/apps/images totals + sample apps",
         args={}),

    # ---- ops ----
    dict(name="nightly_run", domain="ops", readonly=True,
         description="Execute the nightly orchestrator (snapshots, alerts, movers, brief)",
         args={"storefront": "string=us"}),
    dict(name="niche_softness", domain="ops", readonly=True,
         description="Genre defense heatmap: HHI+churn per category, ranked attack targets",
         args={"storefront": "string=us"}),
    dict(name="arbitrage_scan", domain="ops", readonly=True,
         description="Serplist strike list: weak rivals at ranks 2-8 for tracked keywords",
         args={"app_id": "string", "storefront": "string=us"}),
    dict(name="signals_brief", domain="ops", readonly=True,
         description="Composite morning brief: market HHI, elasticity, price ladders",
         args={"category": "string=6015", "storefront": "string=us"}),

    # ---- hygiene ----
    dict(name="breach_check", domain="hygiene", readonly=True,
         description="OSV.dev point-query breach check for given (ecosystem,name,version) triples",
         args={"packages": "array[{ecosystem,name,version}]*"}),

    # ---- meta ----
    dict(name="health", domain="meta", readonly=True,
         description="Stack health: db size, tables, engine selection, disk, uptime",
         args={}),
]

# ---------------------------------------------------------------- keys
def _load_keys():
    if KEYS_PATH.exists():
        return json.loads(KEYS_PATH.read_text(encoding="utf-8"))
    return {"keys": {}}

def _save_keys(d):
    KEYS_PATH.write_text(json.dumps(d, indent=1), encoding="utf-8")

def issue_key(label: str) -> dict:
    raw = "wmm_" + secrets.token_urlsafe(30)
    digest = hashlib.sha256(raw.encode()).hexdigest()
    hint = raw[:8] + "…" + raw[-4:]
    d = _load_keys()
    d["keys"][digest] = {
        "label": label, "hint": hint, "scope": "read-write-internal",
        "created_at": datetime.datetime.utcnow().isoformat(timespec="seconds"),
        "last_used_at": None, "calls": 0,
    }
    _save_keys(d)
    return {"raw_key": raw, "hint": hint, "label": label,
            "note": "RAW KEY SHOWN ONCE — store it now. Server keeps only the sha256."}

def find_key(raw: str) -> dict | None:
    if not raw:
        return None
    digest = hashlib.sha256(raw.strip().encode()).hexdigest()
    d = _load_keys()
    return d["keys"].get(digest, None)

def touch_key(digest: str) -> None:
    d = _load_keys()
    k = d["keys"].get(digest)
    if k:
        k["last_used_at"] = datetime.datetime.utcnow().isoformat(timespec="seconds")
        k["calls"] = k.get("calls", 0) + 1
        _save_keys(d)

def revoke_key(hint_prefix: str) -> int:
    d = _load_keys()
    victims = [dg for dg, k in d["keys"].items()
               if k["hint"].startswith(hint_prefix)]
    for dg in victims:
        del d["keys"][dg]
    _save_keys(d)
    return len(victims)

def list_hints() -> list:
    return [{"hint": k["hint"], "label": k["label"], "created": k["created_at"],
             "calls": k.get("calls", 0), "last_used": k.get("last_used_at")}
            for k in _load_keys()["keys"].values()]

# ---------------------------------------------------------------- config generators
def config_generators(base_url: str) -> dict:
    server = f'[mcp_servers.wmm-intel]\nurl = "{base_url}"\nheader = ["authorization", "Bearer <YOUR_WMM_KEY>"]'
    claude = json.dumps({
        "mcpServers": {"wmm-intel": {
            "url": base_url,
            "headers": {"authorization": "Bearer <YOUR_WMM_KEY>"}}}}, indent=2)
    cursor = json.dumps({"mcpServers": {"wmm-intel": {"url": base_url}}}, indent=2)
    return {
        "codex_toml": server,
        "claude_desktop_json": claude,
        "cursor_json": cursor,
        "curl_example": (
            f'curl -X POST {base_url} -H "Content-Type: application/json" '
            f'-H "authorization: Bearer <YOUR_WMM_KEY>" -d '
            f'\'{{"jsonrpc":"2.0","id":1,"method":"tools/call",'
            f'"params":{{"name":"app_lookup","arguments":{{"app_id":"1130616675"}}}}}}\''),
    }

# ---------------------------------------------------------------- dispatch
_RATE = {}

def _ratelimit(key_id: str) -> bool:
    now = time.time()
    win = _RATE.setdefault(key_id, [])
    while win and now - win[0] > RATE_WINDOW_S:
        win.pop(0)
    if len(win) >= RATE_LIMIT:
        return False
    win.append(now)
    return True

def _db_health() -> dict:
    import sqlite3, os, shutil
    size = DB_PATH.stat().st_size if DB_PATH.exists() else 0
    tables = []
    engine = "python"
    try:
        con = sqlite3.connect(str(DB_PATH))
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        con.close()
    except Exception:
        pass
    try:
        import importlib.util as iu
        here = HERE / "sensors_rs.pyd"
        engine = "rust" if here.exists() else "python"
    except Exception:
        pass
    disk = shutil.disk_usage(str(HERE)).free
    return {"db_bytes": size, "tables": tables, "sensor_engine": engine,
            "disk_free_gb": round(disk / 1e9, 2)}

_ERR_VERBOSE = False

def call_tool(name: str, args: dict) -> dict:
    """Direct dispatch into WMM modules; returns JSON-able dicts."""
    if name == "app_lookup":
        import engine; return engine.lookup(args["app_id"], args.get("country", "us"))
    if name == "app_search":
        import engine; return {"results": engine.search(args["term"], limit=int(args.get("limit", 8)))}
    if name == "charts_snapshot":
        import engine; return engine.snapshot(args.get("category", "6015"),
            args.get("feed", "top-grossing"), args.get("storefront", "us"),
            int(args.get("num", 50)))
    if name == "movers":
        import engine; return engine.movers(args.get("category", "6015"),
            args.get("feed", "top-grossing"), args.get("storefront", "us"),
            args.get("days", 30))
    if name == "revenue_estimate":
        import revenue; return revenue.revenue_estimate(
            args["ranks"], float(args.get("price_tier_usd", 9.99)),
            storefront=args.get("storefront", "us"))
    if name == "app_reviews":
        import audit; return {"reviews": audit.reviews(args["app_id"], limit=int(args.get("limit", 20)))}
    if name == "aso_audit":
        import audit, engine
        m = engine.lookup(args["app_id"])
        if "raw" not in m:
            return {"error": m.get("error", "lookup failed")}
        return audit.aso_audit(m["raw"])
    if name == "viral_top":
        import alpha_viral; return {"top": alpha_viral.top(
            args.get("hours", 48), args.get("limit", 10))}
    if name == "viral_hooks":
        import alpha_viral; return {"hooks": alpha_viral.hooks(args.get("limit", 15))}
    if name == "viral_sounds":
        import alpha_viral; return {"sounds": alpha_viral.sounds(args.get("limit", 10))}
    if name == "viral_share":
        import alpha_viral; return {"share_leaders": alpha_viral.shareratio(args.get("limit", 10))}
    if name == "viral_ingest":
        import alpha_viral; return alpha_viral.ingest(args.get("pages", 3))
    if name == "featuring_check":
        import alpha_social; return alpha_social.featuring(args["app_id"], args.get("storefront", "us"))
    if name == "promo_radar":
        import alpha_demand; return {"events": alpha_demand.promo_scan(args["app_ids"])}
    if name == "demand_expand":
        import alpha_demand; return {"candidates": alpha_demand.expand(
            args["seeds"], args.get("storefront", "us"))[:20]}
    if name == "refcorpus_harvest":
        import refcorpus_corpus; return refcorpus_corpus.harvest(int(args.get("routes", 9)))
    if name == "refcorpus_stats":
        import refcorpus_corpus; return refcorpus_corpus.stats()
    if name == "nightly_run":
        import nightly; return nightly.run(args.get("storefront", "us"))
    if name == "niche_softness":
        import niche_grid; g = niche_grid.grid(args.get("storefront", "us"))
        return {"report": g["report"], "top_targets": g["ranking"][:10]}
    if name == "arbitrage_scan":
        import arbitrage
        app = args.get("app_id")
        if not app:
            import sqlite3
            con = sqlite3.connect(str(DB_PATH))
            row = con.execute("SELECT app_id FROM serp ORDER BY ts DESC LIMIT 1").fetchone()
            app = row[0] if row else "1130616675"
        return arbitrage.scan(app, args.get("storefront", "us"))
    if name == "signals_brief":
        import signals; return {"brief": signals.all_signals(
            args.get("category", "6015"), args.get("storefront", "us"))[:4000]}
    if name == "breach_check":
        import library_breaches
        return library_breaches.check_dependencies(
            [(p["ecosystem"], p["name"], p["version"]) for p in args["packages"]])
    if name == "health":
        return {**_db_health(), "tools": len(TOOLS), "uptime_s": round(time.time() - _BOOT, 1)}
    return {"error": f"unknown tool: {name}"}

_BOOT = time.time()

def rpc(msg: dict, authed_digest: str | None) -> dict:
    method = msg.get("method", "")
    mid = msg.get("id")
    def ok(result):
        return {"jsonrpc": "2.0", "id": mid, "result": result}
    def err(code, text):
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": text}}

    if method == "initialize":
        return ok({"protocolVersion": PROTOCOL,
                   "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": {"name": "wmm-full-intel", "version": "2.0.0"},
                   "instructions":
                       "WMM full-stack intelligence: store-intel, viral alpha, "
                       "refcorpus corpus, ops automation, breach hygiene. "
                       "Enumerate tools/list; everything read-only internally."})
    if method == "ping":
        return ok({})
    if method.startswith("notifications/"):
        return None
    if method == "tools/list":
        return ok({"tools": [{
            "name": t["name"], "description": t["description"],
            "inputSchema": {"type": "object",
                "properties": {k.split("=")[0].rstrip("*"): {"type": k.split("=")[0].rstrip("*") and "string"}
                               for k in [v for v in t["args"].values()]} or {},
                "required": [k.split("=")[0].rstrip("*") for k, v in t["args"].items() if v.endswith("*")]},
            "annotations": {"domain": t["domain"], "readonly": t["readonly"]},
        } for t in TOOLS]})
    if method == "tools/call":
        if not authed_digest:
            return err(-32001, "WMM key required (run: python wmm_full.py issue <label>)")
        p = msg.get("params", {})
        name, args = p.get("name", ""), p.get("arguments", {}) or {}
        try:
            out = call_tool(name, args)
            return ok({"content": [{"type": "text",
                                    "text": json.dumps(out, default=str)[:14000]}],
                       "isError": bool(isinstance(out, dict) and out.get("error"))})
        except Exception as e:
            detail = traceback.format_exc(limit=2) if _ERR_VERBOSE else str(e)[:200]
            return ok({"content": [{"type": "text", "text": f"tool error: {detail}"}],
                       "isError": True})
    return err(-32601, f"method not found: {method}")

# ---------------------------------------------------------------- http
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass

    def _send(self, code, obj):
        raw = json.dumps(obj, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path.rstrip("/") == "/api/mcp":
            return self._send(405, {"error": "POST JSON-RPC only",
                                    "contract": config_generators(self._base())})
        return self._send(404, {"error": "no route"})

    def _base(self):
        host = self.headers.get("Host", "127.0.0.1:8890")
        return f"http://{host}/api/mcp"

    def do_POST(self):
        if self.path.rstrip("/") != "/api/mcp":
            return self._send(404, {"error": "no route"})
        raw = self.headers.get("authorization", "")
        token = raw.removeprefix("Bearer ").strip()
        digest = hashlib.sha256(token.encode()).hexdigest() if token else None
        entry = find_key(token) if token else None
        if token and not entry:
            return self._send(401, {"error": "invalid key"})
        try:
            ln = int(self.headers.get("Content-Length", 0))
            msgs = json.loads(self.rfile.read(ln).decode() or "{}")
        except Exception as e:
            return self._send(400, {"error": f"bad json: {e}"})
        batch = msgs if isinstance(msgs, list) else [msgs]
        out = []
        for m in batch:
            if entry and not _ratelimit(digest):
                out.append({"jsonrpc": "2.0", "id": m.get("id"),
                            "error": {"code": -32002, "message": "rate limited (600/60s)"}})
                continue
            res = rpc(m, digest)
            if res is not None:
                out.append(res)
        if entry:
            touch_key(digest)
        payload = out[0] if (len(out) == 1 and not isinstance(msgs, list)) else (out or None)
        self._send(200, payload)

def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "serve"
    if cmd == "issue":
        print(json.dumps(issue_key(sys.argv[2] if len(sys.argv) > 2 else "internal"), indent=1))
    elif cmd == "keys":
        print(json.dumps(list_hints(), indent=1))
    elif cmd == "revoke":
        print(f"revoked {revoke_key(sys.argv[2])} key(s)")
    elif cmd == "config":
        base = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8890/api/mcp"
        print(json.dumps(config_generators(base), indent=1))
    elif cmd == "serve":
        port = int(sys.argv[2]) if len(sys.argv) > 2 else 8890
        print(f"WMM full MCP -> http://127.0.0.1:{port}/api/mcp "
              f"({len(TOOLS)} tools, reference-doctrine gates)  Ctrl+C stops")
        ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
    else:
        print(__doc__)

if __name__ == "__main__":
    main()
