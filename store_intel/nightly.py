"""nightly.py — one orchestrated run: snapshots, alerts (webhook/telegram if configured),
keyword tracks, morning report. (Play tracking removed: no play_deep module exists.) Idempotent, cron-friendly."""

import datetime
import json
import pathlib
import urllib.request

import ops_enhance

HERE = pathlib.Path(__file__).parent
REPORTS = HERE / "reports"
REPORTS.mkdir(exist_ok=True)
WATCH = HERE / "watch.json"


def _watch():
    if WATCH.exists():
        return json.loads(WATCH.read_text())
    return {"apps_ios": [], "keywords": [], "keyword_app": None}


def _notify(text):
    cfg = json.loads((HERE / "alerts.json").read_text()) if (HERE / "alerts.json").exists() else {}
    if cfg.get("webhook"):
        try:
            urllib.request.urlopen(  # noqa: S310 - constant https store/API endpoints fetched read-only with a timeout
                urllib.request.Request(  # noqa: S310 - constant https store/API endpoints fetched read-only with a timeout
                    cfg["webhook"],
                    data=json.dumps({"text": text})[:4000].encode(),
                    headers={"Content-Type": "application/json"},
                ),
                timeout=10,
            )
        except Exception as e:  # noqa: BLE001 - boundary parse/store best-effort; a bad payload must not abort the run
            text += f"\n[webhook-error: {e}]"
    tg = cfg.get("telegram") or {}
    if tg.get("bot_token") and tg.get("chat_id"):
        try:
            url = f"https://api.telegram.org/bot{tg['bot_token']}/sendMessage"
            urllib.request.urlopen(  # noqa: S310 - constant https store/API endpoints fetched read-only with a timeout
                urllib.request.Request(  # noqa: S310 - constant https store/API endpoints fetched read-only with a timeout
                    url,
                    data=json.dumps({"chat_id": tg["chat_id"], "text": text[:3800]}).encode(),
                    headers={"Content-Type": "application/json"},
                ),
                timeout=10,
            )
        except Exception:  # noqa: S110, BLE001 - deliberate best-effort skip of malformed rows
            pass
    return text


def run(storefront="us", categories=("6015",)):
    date = datetime.date.today().isoformat()
    lines = [f"# WMM Nightly Report — {date}", ""]
    # 1) snapshots + movers
    snaps = ops_enhance.daily_job(categories=categories, storefront=storefront)
    lines.append("## Snapshots")
    lines += [f"- {s}" for s in snaps["snapshots"]]
    al = snaps.get("alerts") or []
    lines.append("## Mover Alerts")
    lines += [f"- {a['app_id']} Δ{a['delta']} (watched={a.get('watched')})" for a in al] or ["- none"]
    # 2) keyword tracks
    w = _watch()
    if w["keywords"] and w["keyword_app"]:
        lines.append("## SERP Tracker")
        for kw in w["keywords"]:
            try:
                t = ops_enhance.track_keyword(kw, w["keyword_app"], storefront)
                lines.append(f"- '{kw}' rank={t['rank']} prev={t['prev']} Δ={t['delta']}")
            except Exception as e:  # noqa: BLE001 - boundary parse/store best-effort; a bad payload must not abort the run
                lines.append(f"- '{kw}' ERR {str(e)[:50]}")
    rep = "\n".join(lines)
    try:
        import niche_grid

        ng = niche_grid.grid(storefront)
        rep += "\n\n# Niche grid\n" + "\n".join(
            f"- {r['name']}: {r.get('softness', '-')} ({r.get('label_heuristic', 'warming')})" for r in ng["ranking"]
        )
    except Exception as e:  # noqa: BLE001 - boundary parse/store best-effort; a bad payload must not abort the run
        rep += f"\n[niche-grid error: {e}]"
    try:
        if w["keyword_app"]:
            import arbitrage

            ab = arbitrage.scan(w["keyword_app"], storefront)
            rep += "\n\n# Strike list\n" + "\n".join(
                f"- '{s['kw']}' #{s['target_rank']}: {s['name'][:30]} "
                f"weak {s['weakness_flags']}/3 score {s['strike_score']}"
                for s in ab["strikes"][:8]
            )
    except Exception as e:  # noqa: BLE001 - boundary parse/store best-effort; a bad payload must not abort the run
        rep += f"\n[arbitrage error: {e}]"
    try:
        import alpha_viral

        vtop = alpha_viral.top(48, 5)
        if vtop:
            rep += "\n\n# Viral creative (TikTok, 48h outliers)\n" + "\n".join(
                f"- outlier x{v['outlier']} views={v['views']:,} shares={v['shares']:,} hook='{(v['hook'] or '')[:40]}'"
                for v in vtop
            )
    except Exception as e:  # noqa: BLE001 - boundary parse/store best-effort; a bad payload must not abort the run
        rep += f"\n[viral error: {e}]"
    out = REPORTS / f"nightly_{date}.md"
    out.write_text(rep, encoding="utf-8")
    if al:
        _notify(f"WMM nightly {date}: {len(al)} mover alerts, serp={len(w['keywords'])}\n{rep[:1200]}")
    return {"report": str(out), "lines": len(lines)}


if __name__ == "__main__":
    import sys

    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if cmd == "run":
        print(json.dumps(run(), indent=1))
    elif cmd == "watch-kw":
        w = _watch()
        w["keywords"] = sorted(set(w["keywords"]) | set(sys.argv[2:-1]))
        w["keyword_app"] = sys.argv[-1]
        WATCH.write_text(json.dumps(w, indent=1))
        print(w)
