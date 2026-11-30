"""dashboard.py — curves + alpha feed. Serves:
  /            overview: sparklines for SERP ranks, Play ratings, mover alert log
  /api/history?kind=serp|play&key=...   JSON history
Stdlib only. Run: python dashboard.py [port]  -> http://127.0.0.1:9317"""
import json, sqlite3, pathlib, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import urllib.parse

HERE = pathlib.Path(__file__).parent
DB = HERE / "intel.db"
KW = HERE / "keywords.db"

CSS = """body{font-family:Segoe UI,sans-serif;background:#0f1115;color:#ddd;margin:0;padding:14px}
h2{color:#9fb4ff;font-size:15px}.card{background:#161a22;border-radius:10px;padding:10px;margin:8px 0;display:inline-block;vertical-align:top;margin-right:10px}
.spark{stroke:#4da3ff;fill:none;stroke-width:2}.dot{fill:#e05555}td,th{padding:3px 10px;font-size:12px}"""

def spark(points, w=180, h=40):
    pts = [p for p in points if p is not None]
    if len(pts) < 2: return "<svg width=w height=h><text x=4 y=25 fill='#666' font-size=11>collecting…</text></svg>"
    lo, hi = min(pts), max(pts)
    rng = (hi - lo) or 1
    step = w // (len(pts) - 1)
    coords = " ".join(f"{i*step},{h-4-int((p-lo)/rng*(h-8))}" for i, p in enumerate(pts))
    last = coords.split()[-1]
    return (f"<svg width='{w}' height='{h}'><polyline class='spark' points='{coords}'/>"
            f"<circle class='dot' cx='{last.split(',')[0]}' cy='{last.split(',')[1]}' r='3'/></svg>"
            f"<small style=color:#8a93a6>{pts[0]}→{pts[-1]}</small>")

def serp_rows():
    c = sqlite3.connect(KW)
    c.execute("CREATE TABLE IF NOT EXISTS serp(ts TEXT, kw TEXT, storefront TEXT, app_id TEXT, rank INTEGER)")
    return c.execute("""SELECT kw, app_id, GROUP_CONCAT(rank), COUNT(*) FROM serp
        GROUP BY kw, app_id ORDER BY COUNT(*) DESC LIMIT 12""").fetchall()

def play_rows():
    c = sqlite3.connect(DB)
    c.execute("""CREATE TABLE IF NOT EXISTS play_history(
        ts TEXT, package TEXT, rating REAL, downloads_band TEXT,
        updated_label TEXT, page_hash TEXT, whats_new TEXT, neighbors TEXT)""")
    return c.execute("""SELECT package, GROUP_CONCAT(rating), COUNT(*) FROM play_history
        GROUP BY package ORDER BY COUNT(*) DESC LIMIT 12""").fetchall()

def pierce_latest(n=6):
    c = sqlite3.connect(DB)
    try:
        return c.execute("SELECT ts, app_id, substr(payload,1,90) FROM web_pierce ORDER BY ts DESC LIMIT ?", (n,)).fetchall()
    except Exception:
        return []

PAGE = "<html><head><meta charset=utf-8><title>WMM Intel Curves</title><style>{css}</style></head><body><h1>📈 WMM INTELLIGENCE CURVES</h1>{body}<footer style=color:#666>built nightly · sparkline endpoints = latest</footer></body></html>"

def render():
    b = "<h2>Keyword rank history (App Store SERP)</h2>"
    for kw, app, ranks, n in serp_rows():
        vals = [int(x) if x not in ("None","", None) else None for x in (ranks or "").split(",")]
        b += f"<div class=card><b>{kw}</b> <small>app {app} ({n} runs)</small><br>{spark(vals)}</div>"
    b += "<h2>Play ratings over visits</h2>"
    for pkg, rats, n in play_rows():
        vals = [float(x) for x in (rats or "").split(",") if x not in ("None","",None)]
        b += f"<div class=card><b>{pkg}</b> <small>({n} visits)</small><br>{spark(vals)}</div>"
    b += "<h2>Latest App Store web pierces</h2><table><tr><th>ts</th><th>app</th><th>payload head</th></tr>"
    for ts, app, head in pierce_latest():
        b += f"<tr><td>{ts}</td><td>{app}</td><td>{head}</td></tr>"
    b += "</table>"
    return PAGE.format(css=CSS, body=b)

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self,*a): pass
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/api/history":
            q = urllib.parse.parse_qs(u.query)
            kind, key = q.get("kind",["serp"])[0], q.get("key",[""])[0]
            if kind == "serp":
                c = sqlite3.connect(KW)
                rows = c.execute("SELECT ts, rank FROM serp WHERE kw=? ORDER BY ts", (key,)).fetchall()
            else:
                c = sqlite3.connect(DB)
                rows = c.execute("SELECT ts, rating FROM play_history WHERE package=? ORDER BY ts", (key,)).fetchall()
            return self._send(json.dumps(rows).encode())
        return self._send(render().encode())
    def _send(self, raw, code=200, ctype="text/html; charset=utf-8"):
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Connection", "close"); self.end_headers(); self.wfile.write(raw)

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9317
    print(f"Curves -> http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
