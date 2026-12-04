"""wmm.py — unified dispatcher for the store-intel suite.
Usage: python wmm.py <command> [args...]
Commands are grouped: intel / pierce / signals / ops / serve."""

import json
import sys


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0
    c, a = argv[0], argv[1:]
    if c == "lookup":
        import engine

        print(json.dumps(engine.lookup(*a[:2] or ["324684580"]), indent=1)[:1500])
    elif c == "search":
        import engine

        print(json.dumps(engine.search(" ".join(a)), indent=1))
    elif c == "charts":
        import engine

        print(json.dumps(engine.top_charts(*a)[:15], indent=1))
    elif c == "snap":
        import engine

        print(engine.snapshot(*a))
    elif c == "movers":
        import engine

        print(json.dumps(engine.movers(*a), indent=1))
    elif c == "revenue":
        import revenue

        print(
            json.dumps(
                revenue.revenue_estimate([{"app_id": x.split("=")[0], "rank": int(x.split("=")[1])} for x in a]),
                indent=1,
            )
        )
    elif c == "reviews":
        import audit

        print(json.dumps(audit.reviews(a[0]), indent=1)[:1500])
    elif c == "aso":
        import audit
        import engine

        m = engine.lookup(a[0])
        print(
            json.dumps(
                audit.aso_audit(m["raw"]) if "raw" in m else {"error": m.get("error", "lookup failed")}, indent=1
            )
        )
    elif c == "pierce":
        import pierce

        print(json.dumps(pierce.pierce_and_store(*a), indent=1)[:1600])
    elif c == "play":
        import pierce

        print(json.dumps(pierce.play_scout(*a), indent=1))
    elif c == "topics":
        import ops_enhance

        print(json.dumps(ops_enhance.mine_topics(a[0]), indent=1)[:1800])
    elif c == "track":
        import ops_enhance

        print(json.dumps(ops_enhance.track_keyword(a[0], a[1]), indent=1))
    elif c == "serp":
        import ops_enhance

        print(json.dumps(ops_enhance.kw_report(a[0]), indent=1))
    elif c == "alerts":
        import ops_enhance

        print(json.dumps(ops_enhance.movers_alerts(*a), indent=1))
    elif c == "nightly":
        import nightly

        print(json.dumps(nightly.run(*a), indent=1))
    elif c == "grid":
        import niche_grid

        _g = a or ["us"]
        print(json.dumps(niche_grid.grid(*_g[:2], limit=int(_g[2]) if len(_g) > 2 else 50), indent=1)[:2200])
    elif c == "market":
        import signals

        print(json.dumps(signals.market(*a), indent=1))
    elif c == "velocity":
        import signals

        print(json.dumps(signals.velocity(a), indent=1))
    elif c == "elastic":
        import signals

        print(json.dumps(signals.elasticity(*a), indent=1))
    elif c == "price":
        import signals

        print(json.dumps(signals.price_insights(), indent=1))
    elif c == "arbitrage":
        import arbitrage

        sf = a[1] if len(a) > 1 else "us"
        print(json.dumps(arbitrage.scan(a[0] if a else None, sf), indent=1)[:2400])
    elif c == "viral-top":
        import alpha_viral

        print(json.dumps(alpha_viral.top(*(a or [48, 10])), indent=1)[:2200])
    elif c == "viral-hooks":
        import alpha_viral

        print(json.dumps(alpha_viral.hooks(*(a or [15])), indent=1))
    elif c == "viral-ingest":
        import alpha_viral

        print(json.dumps(alpha_viral.ingest(*(a or [3])), indent=1))
    elif c == "brief":
        import signals

        print(signals.all_signals(*(a or ["6015", "us"])))
    elif c == "serve-mcp":
        from http.server import ThreadingHTTPServer

        import mcp_server

        port = int(a[0]) if a else 8899
        print(f"mcp on :{port}")
        ThreadingHTTPServer(("127.0.0.1", port), mcp_server.H).serve_forever()
    elif c == "dash":
        from http.server import ThreadingHTTPServer

        import dashboard

        port = int(a[0]) if a else 9317
        print(f"dash on :{port}")
        ThreadingHTTPServer(("127.0.0.1", port), dashboard.H).serve_forever()
    elif c == "issue":
        import mcp_server

        print(mcp_server.issue(a[0] if a else "anon"))
    else:
        print(f"unknown command '{c}'\n")
        print(USAGE)
        return 1
    return 0


USAGE = """WMM STORE-INTEL SUITE
  intel : lookup <id> | search <term> | charts [cat feed sf n] | snap ...
          movers [cat feed sf days] | revenue app=rank... | reviews <id> | aso <id>
  pierce: pierce <app_id> [sf] | play <package>  (pierce and play are experimental; need STORE_INTEL_EXPERIMENTAL_SCRAPE=1)
  ops   : topics <id> | track <kw> <appid> | serp <appid> | alerts [cat feed sf thr days]
          nightly
  market: grid [sf] | market [cat sf] | velocity <ids...> | elastic | price | brief
  serve : serve-mcp [port=8899] | dash [port=9317] | issue <owner>"""

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
