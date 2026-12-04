"""store_intel.mcp_server — token-gated READ-ONLY MCP server over JSON-RPC.
Streamable-HTTP style: POST /api/mcp with Authorization: Bearer <token>.
Issue tokens: python mcp_server.py issue <owner-label>
Serve:        python mcp_server.py serve [port]"""

import json
import pathlib
import secrets
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import audit
import engine
import revenue

HERE = pathlib.Path(__file__).parent
TOKENS = HERE / "tokens.json"
PROTOCOL = "2024-11-05"

TOOLS = [
    {
        "name": "app_lookup",
        "description": "Public App Store metadata, ratings, pricing for an app id",
        "inputSchema": {
            "type": "object",
            "required": ["app_id"],
            "properties": {"app_id": {"type": "string"}, "country": {"type": "string", "default": "us"}},
        },
    },
    {
        "name": "app_search",
        "description": "Search App Store by term (public API)",
        "inputSchema": {
            "type": "object",
            "required": ["term"],
            "properties": {"term": {"type": "string"}, "limit": {"type": "integer", "default": 8}},
        },
    },
    {
        "name": "charts_snapshot",
        "description": "Persist + return current top-grossing/free/paid chart for a category; movers need daily snapshots",
        "inputSchema": {
            "type": "object",
            "required": ["category"],
            "properties": {
                "category": {"type": "string", "default": "6015"},
                "feed": {"enum": ["top-free", "top-paid", "top-grossing"], "default": "top-grossing"},
                "storefront": {"type": "string", "default": "us"},
                "num": {"type": "integer", "default": 50},
            },
        },
    },
    {
        "name": "movers",
        "description": "Rank movers between oldest window and latest snapshot",
        "inputSchema": {
            "type": "object",
            "properties": {
                "category": {"type": "string", "default": "6015"},
                "feed": {"type": "string", "default": "top-grossing"},
                "storefront": {"type": "string", "default": "us"},
                "days": {"type": "integer", "default": 30},
            },
        },
    },
    {
        "name": "revenue_estimate",
        "description": "MODELED revenue/downloads from rank list (transparent formula, estimate_modeled=true)",
        "inputSchema": {
            "type": "object",
            "required": ["ranks"],
            "properties": {
                "ranks": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"app_id": {"type": "string"}, "rank": {"type": "integer"}},
                    },
                },
                "price_tier_usd": {"type": "number", "default": 9.99},
                "storefront": {"type": "string", "default": "us"},
            },
        },
    },
    {
        "name": "app_reviews",
        "description": "Latest public customer reviews (iTunes RSS)",
        "inputSchema": {
            "type": "object",
            "required": ["app_id"],
            "properties": {"app_id": {"type": "string"}, "limit": {"type": "integer", "default": 20}},
        },
    },
    {
        "name": "aso_audit",
        "description": "Metadata hygiene audit from public listing (heuristic)",
        "inputSchema": {"type": "object", "required": ["app_id"], "properties": {"app_id": {"type": "string"}}},
    },
    {
        "name": "review_topics",
        "description": "Mine loves/gripes/quick-wins from latest public reviews of an app",
        "inputSchema": {"type": "object", "required": ["app_id"], "properties": {"app_id": {"type": "string"}}},
    },
    {
        "name": "keyword_track",
        "description": "Record today's App Store SERP rank for a keyword+app; returns rank and history",
        "inputSchema": {
            "type": "object",
            "required": ["kw", "app_id"],
            "properties": {
                "kw": {"type": "string"},
                "app_id": {"type": "string"},
                "storefront": {"type": "string", "default": "us"},
            },
        },
    },
    {
        "name": "niche_softness",
        "description": "Relative genre contest ranking from rank-weight concentration and churn (heuristic, not market share)",
        "inputSchema": {"type": "object", "properties": {"storefront": {"type": "string", "default": "us"}}},
    },
]


def load_tokens():
    return json.loads(TOKENS.read_text()) if TOKENS.exists() else {}


def save_tokens(t):
    TOKENS.write_text(json.dumps(t, indent=1))


def issue(owner):
    tok = "wmm_" + secrets.token_urlsafe(24)
    t = load_tokens()
    t[tok] = {"owner": owner, "scope": "read-only", "issued": str(engine.datetime.datetime.utcnow())}
    save_tokens(t)
    return tok


def _lazy(mod):
    import importlib

    return importlib.import_module(mod)


def call_tool(name, args):
    if name == "app_lookup":
        return engine.lookup(args["app_id"], args.get("country", "us"))
    if name == "app_search":
        return engine.search(args["term"], limit=args.get("limit", 8))
    if name == "charts_snapshot":
        return engine.snapshot(
            args.get("category", "6015"),
            args.get("feed", "top-grossing"),
            args.get("storefront", "us"),
            args.get("num", 50),
        )
    if name == "movers":
        return engine.movers(
            args.get("category", "6015"),
            args.get("feed", "top-grossing"),
            args.get("storefront", "us"),
            args.get("days", 30),
        )
    if name == "revenue_estimate":
        return revenue.revenue_estimate(
            args["ranks"], float(args.get("price_tier_usd", 9.99)), storefront=args.get("storefront", "us")
        )
    if name == "app_reviews":
        return audit.reviews(args["app_id"], limit=args.get("limit", 20))
    if name == "aso_audit":
        m = engine.lookup(args["app_id"])
        if "raw" in m:
            return audit.aso_audit(m["raw"])
        return {"error": m.get("error", "lookup failed"), "hint": "verify app_id/country"}
    if name == "review_topics":
        return _lazy("ops_enhance").mine_topics(args["app_id"])
    if name == "keyword_track":
        return _lazy("ops_enhance").track_keyword(args["kw"], args["app_id"], args.get("storefront", "us"))
    if name == "niche_softness":
        g = _lazy("niche_grid").grid(args.get("storefront", "us"))
        return {"report": g["report"], "top_defense_targets": g["ranking"][:10]}
    return {"error": f"unknown tool {name}"}


def rpc(msg):
    m = msg.get("method", "")
    if m == "initialize":
        return {
            "protocolVersion": PROTOCOL,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "wmm-store-intel", "version": "1.0"},
        }
    if m == "ping":
        return {}
    if m.startswith("notifications/"):
        return None
    if m == "tools/list":
        return {"tools": [{**t, "readOnlyHint": True} for t in TOOLS]}
    if m == "tools/call":
        p = msg.get("params", {})
        try:
            out = call_tool(p["name"], p.get("arguments", {}))
        except Exception as e:  # noqa: BLE001 - boundary parse/store best-effort; a bad payload must not abort the run
            return {"content": [{"type": "text", "text": f"tool error: {e}"}], "isError": True}
        return {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(out)[:14000],
                    "modeled": bool(isinstance(out, dict) and out.get("estimate_modeled")),
                }
            ]
        }
    return {"error": {"code": -32601, "message": f"method {m} not found"}}


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_GET(self):  # mirrors appmonkey contract: GET -> 405
        self.send_response(405)
        self.send_header("Allow", "POST")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        if self.path.rstrip("/") != "/api/mcp":
            return self._send(404, {"error": "no route"})
        auth = self.headers.get("Authorization", "")
        tok = auth.removeprefix("Bearer ").strip()
        if tok not in load_tokens():
            return self._send(401, {"error": "missing or invalid token"})
        try:
            ln = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(ln).decode() or "{}")
        except Exception as e:  # noqa: BLE001 - boundary parse/store best-effort; a bad payload must not abort the run
            return self._send(400, {"error": f"bad json: {e}"})
        if isinstance(body, list):  # batch
            res = [r for r in (rpc(b) for b in body) if r is not None]
            return self._send(200, res if res else None)
        res = rpc(body)
        if res is None:
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._send(200, res)

    def _send(self, code, obj):
        raw = json.dumps(obj or {}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(raw)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "serve"
    if cmd == "issue":
        print(issue(sys.argv[2] if len(sys.argv) > 2 else "anon"))
        sys.exit()
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8899
    print(f"WMM store-intel MCP -> http://127.0.0.1:{port}/api/mcp  (read-only, Bearer token)")
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
