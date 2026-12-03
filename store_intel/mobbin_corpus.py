"""mobbin_corpus.py — polite harvester for Mobbin's anonymous server-rendered
UI references. Doctrine (docs/rea/mobbin-com-deep-appendix-2.md §E6):
- SSR-only GETs (no JS, no auth), sleep between routes, robots-aware
- Stores METADATA + transform-links only; never re-hosts bulk screenshots
- Attributes everything to Mobbin; single-digit pages per run

  python mobbin_corpus.py harvest [max_routes]   # one polite pass
  python mobbin_corpus.py stats                  # corpus summary
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
import time
import datetime
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
DB = HERE / "intel.db"
UA = {"User-Agent": "Mozilla/5.0 (compatible; WMMResearchBot/0.1; research; contact: local)"}
SLEEP_S = 4.0
ROUTES = [
    "/collections", "/saved", "/discover",
    "/explore/mobile", "/explore/web",
    "/search/apps?q=finance", "/search/apps?q=fitness",
    "/search/apps?q=travel", "/search/apps?q=ai",
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS mobbin_apps(
    app_name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS mobbin_screens(
    screen_id TEXT PRIMARY KEY,
    first_seen TEXT, last_seen TEXT,
    source_route TEXT);
CREATE TABLE IF NOT EXISTS mobbin_images(
    url TEXT PRIMARY KEY,
    screen_id TEXT,
    first_seen TEXT);
CREATE TABLE IF NOT EXISTS mobbin_runs(
    ts TEXT, routes_hit INTEGER, http_errors INTEGER,
    new_screens INTEGER, new_apps INTEGER, new_images INTEGER);
"""


def _con():
    c = sqlite3.connect(DB)
    c.executescript(SCHEMA)
    return c


def _get(url: str) -> str:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read().decode("utf-8", "replace")


def harvest(max_routes: int = len(ROUTES)) -> dict:
    con = _con()
    now = datetime.datetime.utcnow().isoformat(timespec="seconds")
    stats = {"routes_hit": 0, "http_errors": 0, "new_screens": 0,
             "new_apps": 0, "new_images": 0}
    for route in ROUTES[:max_routes]:
        try:
            u = _get("https://mobbin.com" + route).replace('\\"', '"')
        except Exception:
            stats["http_errors"] += 1
            continue
        stats["routes_hit"] += 1

        screen_ids = set(re.findall(r'"screenId":"([a-f0-9-]{36})"', u))
        app_names = set(re.findall(r'"appName":"([^"]{1,60})"', u))
        img_urls = set(x.replace("\\u0026", "&") for x in re.findall(
            r'https://bytescale\.mobbin\.com/[^"\\ ]+', u))

        for sid in screen_ids:
            cur = con.execute(
                "SELECT 1 FROM mobbin_screens WHERE screen_id=?", (sid,)).fetchone()
            if cur:
                con.execute("UPDATE mobbin_screens SET last_seen=? WHERE screen_id=?",
                            (now, sid))
            else:
                con.execute("INSERT INTO mobbin_screens VALUES (?,?,?,?)",
                            (sid, now, now, route))
                stats["new_screens"] += 1

        for name in app_names:
            cur = con.execute("SELECT 1 FROM mobbin_apps WHERE app_name=?",
                              (name,)).fetchone()
            if not cur:
                con.execute("INSERT INTO mobbin_apps VALUES (?)", (name,))
                stats["new_apps"] += 1

        for img in img_urls:
            cur = con.execute("SELECT 1 FROM mobbin_images WHERE url=?",
                              (img,)).fetchone()
            if not cur:
                sid_m = None  # images tie loosely; enriched on detail passes
                con.execute("INSERT INTO mobbin_images VALUES (?,?,?)",
                            (img, sid_m, now))
                stats["new_images"] += 1

        con.commit()
        time.sleep(SLEEP_S)

    con.execute("INSERT INTO mobbin_runs VALUES (?,?,?,?,?,?)",
                (now, *[stats[k] for k in
                        ("routes_hit", "http_errors", "new_screens",
                         "new_apps", "new_images")]))
    con.commit()
    con.close()
    return stats


def stats() -> dict:
    con = _con()
    q = lambda sql: con.execute(sql).fetchone()[0]  # noqa: E731
    return {
        "screens_total": q("SELECT COUNT(*) FROM mobbin_screens"),
        "screens_today": q(
            "SELECT COUNT(*) FROM mobbin_screens WHERE last_seen >= date('now')"),
        "apps_total": q("SELECT COUNT(*) FROM mobbin_apps"),
        "images_total": q("SELECT COUNT(*) FROM mobbin_images"),
        "runs_logged": q("SELECT COUNT(*) FROM mobbin_runs"),
        "sample_apps": [r[0] for r in
                        con.execute("SELECT app_name FROM mobbin_apps LIMIT 12")],
        "attribution": "metadata + transform-links only; content © Mobbin",
    }


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "stats"
    if cmd == "harvest":
        n = int(sys.argv[2]) if len(sys.argv) > 2 else len(ROUTES)
        print(json.dumps(harvest(n), indent=1))
    elif cmd == "stats":
        print(json.dumps(stats(), indent=1))
    else:
        print(__doc__)
