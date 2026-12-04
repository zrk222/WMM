"""store_intel.engine — free App Store intelligence core. Stdlib only.
Sources: iTunes Search/Lookup API + Apple RSS marketing charts (both public,
no key). Snapshots accumulate in sqlite; movers computed by diffing."""

import datetime
import json
import pathlib
import sqlite3
import urllib.parse
import urllib.request

DB = pathlib.Path(__file__).parent / "intel.db"
ITUNES = "https://itunes.apple.com"
RSS = "https://rss.applemarketingtools.com/api/v2"


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "wmm-intel/1.0"})  # noqa: S310 - constant https store/API endpoints fetched read-only with a timeout
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 - constant https store/API endpoints fetched read-only with a timeout
        return json.loads(r.read().decode())


def init_db():
    con = sqlite3.connect(DB)
    con.executescript("""
    CREATE TABLE IF NOT EXISTS snapshots(
      ts TEXT, storefront TEXT, category TEXT, feed TEXT,
      rank INTEGER, app_id TEXT, name TEXT, price REAL);
    CREATE INDEX IF NOT EXISTS ix_snap ON snapshots(storefront,category,feed,ts);
    """)
    return con


# ---------- lookup ----------
def lookup(app_id, country="us"):
    d = _get(f"{ITUNES}/lookup?id={app_id}&country={country}")
    if not d.get("results"):
        return {"error": "not found"}
    r = d["results"][0]
    return {
        "app_id": r["trackId"],
        "name": r["trackName"],
        "seller": r.get("sellerName"),
        "price": r.get("formattedPrice"),
        "rating": r.get("averageUserRating"),
        "ratings_count": r.get("userRatingCount"),
        "genre": r.get("primaryGenreName"),
        "genres": r.get("genres"),
        "released": r.get("releaseDate"),
        "updated": r.get("currentVersionReleaseDate"),
        "version": r.get("version"),
        "iap": r.get("trackContentRating"),
        "min_os": r.get("minimumOsVersion"),
        "url": r.get("trackViewUrl"),
        "desc_words": len(r.get("description", "").split()),
        "subtitle": r.get("subtitle", ""),
        "raw": r,
    }


def search(term, country="us", limit=10):
    d = _get(f"{ITUNES}/search?term={urllib.parse.quote(term)}&country={country}&entity=software&limit={limit}")
    return [
        {
            "app_id": a["trackId"],
            "name": a["trackName"],
            "seller": a.get("sellerName"),
            "rating": a.get("averageUserRating"),
            "ratings_count": a.get("userRatingCount"),
        }
        for a in d.get("results", [])
    ]


# ---------- charts + movers ----------
FEEDMAP = {
    "top-free": "topfreeapplications",
    "top-paid": "toppaidapplications",
    "top-grossing": "topgrossingapplications",
}


def top_charts(category="6015", feed="top-grossing", storefront="us", num=50):
    f = FEEDMAP.get(feed, feed)
    url = f"https://itunes.apple.com/{storefront}/rss/{f}/limit={num}/genre={category}/json"
    d = _get(url)
    out = []
    for i, e in enumerate(d["feed"]["entry"], 1):
        out.append(
            {
                "rank": i,
                "app_id": e["id"]["attributes"]["im:id"],
                "name": e["title"]["label"],
                "price": float(e.get("price", {}).get("attributes", {}).get("amount", 0)),
            }
        )
    return out


def snapshot(category, feed, storefront="us", num=50):
    con = init_db()
    ts = datetime.datetime.utcnow().isoformat(timespec="seconds")
    rows = top_charts(category, feed, storefront, num)
    for r in rows:
        con.execute(
            "INSERT INTO snapshots VALUES (?,?,?,?,?,?,?,?)",
            (ts, storefront, category, feed, r["rank"], r["app_id"], r["name"], r["price"]),
        )
    con.commit()
    con.close()
    return {"snapshotted": len(rows), "ts": ts}


def movers(category, feed="top-grossing", storefront="us", days=30):
    """Rank change between the OLDEST snapshot inside the window and the LATEST one.
    delta = rank_then - rank_now, so a positive delta is a riser. Apps absent from
    the oldest snapshot are reported as new entrants (rank_then None), apps absent
    from the latest as exits. Needs at least two distinct snapshot times."""
    days = int(days)
    con = init_db()
    cutoff = (datetime.datetime.utcnow() - datetime.timedelta(days=days)).isoformat(timespec="seconds")
    times = [
        r[0]
        for r in con.execute(
            "SELECT DISTINCT ts FROM snapshots WHERE storefront=? AND category=? AND feed=? AND ts>=? ORDER BY ts",
            (storefront, category, feed, cutoff),
        )
    ]
    chart = f"{storefront}/{category}/{feed}"
    if len(times) < 2:
        con.close()
        return {
            "window_days": days,
            "chart": chart,
            "movers": [],
            "entrants": [],
            "exits": [],
            "note": f"need at least 2 snapshots in the window, have {len(times)}",
        }

    def board(ts):
        return {
            aid: (rk, nm)
            for aid, rk, nm in con.execute(
                "SELECT app_id, rank, name FROM snapshots WHERE storefront=? AND category=? AND feed=? AND ts=?",
                (storefront, category, feed, ts),
            )
        }

    old, new = board(times[0]), board(times[-1])
    con.close()
    out = []
    for aid, (rk_now, nm) in new.items():
        if aid in old and old[aid][0] != rk_now:
            out.append(
                {"app_id": aid, "name": nm, "rank_then": old[aid][0], "rank_now": rk_now, "delta": old[aid][0] - rk_now}
            )
    out.sort(key=lambda x: -abs(x["delta"]))
    entrants = [{"app_id": a, "name": v[1], "rank_now": v[0]} for a, v in new.items() if a not in old]
    exits = [{"app_id": a, "name": v[1], "rank_then": v[0]} for a, v in old.items() if a not in new]
    return {
        "window_days": days,
        "chart": chart,
        "from": times[0],
        "to": times[-1],
        "movers": out[:25],
        "entrants": entrants[:25],
        "exits": exits[:25],
    }


if __name__ == "__main__":
    import sys

    cmd = sys.argv[1]
    if cmd == "lookup":
        print(json.dumps(lookup(sys.argv[2]), indent=1)[:1200])
    elif cmd == "search":
        print(json.dumps(search(" ".join(sys.argv[2:])), indent=1))
    elif cmd == "snap":
        _a = sys.argv[2:]
        print(snapshot(*_a[:3], num=int(_a[3]) if len(_a) > 3 else 50))
    elif cmd == "movers":
        _a = sys.argv[2:]
        print(json.dumps(movers(*_a[:3], days=int(_a[3]) if len(_a) > 3 else 30), indent=1))
    elif cmd == "charts":
        _a = sys.argv[2:]
        print(json.dumps(top_charts(*_a[:3], num=int(_a[3]) if len(_a) > 3 else 50)[:10], indent=1))
