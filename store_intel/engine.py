"""store_intel.engine — free App Store intelligence core. Stdlib only.
Sources: iTunes Search/Lookup API + Apple RSS marketing charts (both public,
no key). Snapshots accumulate in sqlite; movers computed by diffing."""
import json, sqlite3, time, urllib.request, urllib.parse, pathlib, datetime, statistics

DB = pathlib.Path(__file__).parent / "intel.db"
ITUNES = "https://itunes.apple.com"
RSS = "https://rss.applemarketingtools.com/api/v2"

def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "wmm-intel/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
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
    if not d.get("results"): return {"error": "not found"}
    r = d["results"][0]
    return {"app_id": r["trackId"], "name": r["trackName"], "seller": r.get("sellerName"),
            "price": r.get("formattedPrice"), "rating": r.get("averageUserRating"),
            "ratings_count": r.get("userRatingCount"), "genre": r.get("primaryGenreName"),
            "genres": r.get("genres"), "released": r.get("releaseDate"),
            "updated": r.get("currentVersionReleaseDate"), "version": r.get("version"),
            "iap": r.get("trackContentRating"), "min_os": r.get("minimumOsVersion"),
            "url": r.get("trackViewUrl"), "desc_words": len(r.get("description","").split()),
            "subtitle": r.get("subtitle",""), "raw": r}

def search(term, country="us", limit=10):
    d = _get(f"{ITUNES}/search?term={urllib.parse.quote(term)}&country={country}&entity=software&limit={limit}")
    return [{"app_id": a["trackId"], "name": a["trackName"], "seller": a.get("sellerName"),
             "rating": a.get("averageUserRating"), "ratings_count": a.get("userRatingCount")}
            for a in d.get("results", [])]

# ---------- charts + movers ----------
FEEDMAP = {"top-free": "topfreeapplications", "top-paid": "toppaidapplications",
           "top-grossing": "topgrossingapplications"}

def top_charts(category="6015", feed="top-grossing", storefront="us", num=50):
    f = FEEDMAP.get(feed, feed)
    url = f"https://itunes.apple.com/{storefront}/rss/{f}/limit={num}/genre={category}/json"
    d = _get(url)
    out=[]
    for i,e in enumerate(d["feed"]["entry"], 1):
        out.append({"rank": i, "app_id": e["id"]["attributes"]["im:id"],
                    "name": e["title"]["label"],
                    "price": float(e.get("price",{}).get("attributes",{}).get("amount",0))})
    return out

def snapshot(category, feed, storefront="us", num=50):
    con = init_db(); ts = datetime.datetime.utcnow().isoformat(timespec="seconds")
    rows = top_charts(category, feed, storefront, num)
    for r in rows:
        con.execute("INSERT INTO snapshots VALUES (?,?,?,?,?,?,?,?)",
                    (ts, storefront, category, feed, r["rank"], r["app_id"], r["name"], r["price"]))
    con.commit(); con.close()
    return {"snapshotted": len(rows), "ts": ts}

def movers(category, feed="top-grossing", storefront="us", days=30):
    days = int(days)
    con = init_db()
    cutoff = (datetime.datetime.utcnow()-datetime.timedelta(days=days)).isoformat(timespec="seconds")
    def ranks(where_ts):
        rs={}
        for aid,rk in con.execute("""SELECT app_id, MIN(rank) FROM snapshots
            WHERE storefront=? AND category=? AND feed=? AND ts>=?
            GROUP BY app_id""",(storefront,category,feed,where_ts)):
            rs[aid]=rk
        return rs
    old, new = ranks(cutoff), ranks("2000-01-01")
    # newest snapshot per app
    latest={}
    for aid,rk in con.execute("""SELECT app_id, rank FROM snapshots s
        WHERE storefront=? AND category=? AND feed=? AND ts=(
          SELECT MAX(ts) FROM snapshots WHERE storefront=s.storefront AND
          category=s.category AND feed=s.feed)""",(storefront,category,feed)):
        latest[aid]=rk
    names = {a:n for a,n in con.execute("""SELECT app_id, name FROM snapshots
        WHERE storefront=? AND category=? AND feed=? GROUP BY app_id""",
        (storefront,category,feed))}
    out=[]
    for aid,rk_now in latest.items():
        rk_then = old.get(aid)
        if rk_then and rk_then != rk_now:
            out.append({"app_id": aid, "name": names.get(aid), "rank_then": rk_then,
                        "rank_now": rk_now, "delta": rk_then-rk_now})
    out.sort(key=lambda x:-abs(x["delta"]))
    return {"window_days": days, "chart": f"{storefront}/{category}/{feed}", "movers": out[:25]}

if __name__ == "__main__":
    import sys
    cmd=sys.argv[1]
    if cmd=="lookup":  print(json.dumps(lookup(sys.argv[2]), indent=1)[:1200])
    elif cmd=="search":print(json.dumps(search(" ".join(sys.argv[2:])), indent=1))
    elif cmd=="snap":  print(snapshot(*sys.argv[2:]))
    elif cmd=="movers":print(json.dumps(movers(*sys.argv[2:]), indent=1))
    elif cmd=="charts":print(json.dumps(top_charts(*sys.argv[2:])[:10], indent=1))
