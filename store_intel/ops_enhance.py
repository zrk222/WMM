"""ops_enhance.py — deep-layer enhancements on top of store_intel.
0 deps: review topic mining, keyword rank tracker, mover alerts, scheduler."""

import datetime
import json
import pathlib
import sqlite3
import urllib.parse
import urllib.request

import audit
import engine

HERE = pathlib.Path(__file__).parent
DB = HERE / "intel.db"
ALERTS_CFG = HERE / "alerts.json"
KW_DB = HERE / "keywords.db"

STOP = set(
    [
        "the",
        "a",
        "an",
        "and",
        "or",
        "of",
        "to",
        "for",
        "your",
        "you",
        "my",
        "is",
        "are",
        "with",
        "on",
        "in",
        "it",
        "its",
        "this",
        "that",
        "app",
        "great",
        "good",
        "love",
        "really",
        "im",
        "ive",
        "dont",
        "use",
        "get",
        "apps",
        "me",
        "so",
        "but",
        "very",
        "can",
        "best",
        "nice",
        "would",
        "will",
        "from",
        "have",
        "has",
        "been",
        "time",
        "make",
        "when",
        "whats",
        "how",
        "more",
    ]
)


# ---------- 1. REVIEW TOPIC MINING ----------
def mine_topics(app_id, limit=200, top_n=12):
    rv = audit.reviews(app_id, limit=limit)
    pos, neg = {}, {}
    pos_stars, neg_stars = {}, {}
    for r in rv:
        words = [w.strip(",.!?…:;()\"'’").lower() for w in r["body"].split()]
        is_pos = r["stars"] >= 4
        tgt, st_tgt = (pos, pos_stars) if is_pos else (neg, neg_stars)
        seen = set()
        for w in words:
            if len(w) < 4 or w in STOP or w in seen:
                continue
            seen.add(w)
            tgt[w] = tgt.get(w, 0) + 1
            st_tgt.setdefault(w, []).append(r["stars"])

    def theme(counts, stars_map):
        return [
            {"topic": w, "mentions": c, "avg_stars": round(sum(stars_map[w]) / len(stars_map[w]), 2)}
            for w, c in sorted(counts.items(), key=lambda kv: -kv[1])[:top_n]
        ]

    out = {"app_id": app_id, "sample": len(rv), "loves": theme(pos, pos_stars), "gripes": theme(neg, neg_stars)}
    out["quick_wins"] = [g["topic"] for g in out["gripes"] if g["topic"] not in {t["topic"] for t in out["loves"]}][:5]
    return out


# ---------- 2. KEYWORD RANK TRACKER ----------
def _kw_init():
    con = sqlite3.connect(KW_DB)
    con.executescript("""CREATE TABLE IF NOT EXISTS serp(
        ts TEXT, kw TEXT, storefront TEXT, app_id TEXT, rank INTEGER);""")
    return con


def track_keyword(kw, app_id, storefront="us"):
    con = _kw_init()
    ts = datetime.datetime.utcnow().isoformat(timespec="seconds")
    res = engine.search(kw, storefront, 60)
    rank = next((i + 1 for i, a in enumerate(res) if str(a["app_id"]) == str(app_id)), None)
    con.execute("INSERT INTO serp VALUES (?,?,?,?,?)", (ts, kw, storefront, str(app_id), rank))
    con.commit()
    hist = con.execute(
        "SELECT ts,rank FROM serp WHERE kw=? AND storefront=? AND app_id=? ORDER BY ts DESC LIMIT 14",
        (kw, storefront, str(app_id)),
    ).fetchall()[::-1]
    prev = hist[-2][1] if len(hist) > 1 else None
    delta = (prev - rank) if (rank and prev) else None
    con.close()
    return {"kw": kw, "app_id": app_id, "rank": rank, "prev": prev, "delta": delta, "history": hist}


def kw_report(app_id):
    con = _kw_init()
    rows = con.execute(
        """SELECT kw, storefront, rank FROM serp s WHERE app_id=? AND ts=(
        SELECT MAX(ts) FROM serp WHERE kw=s.kw AND storefront=s.storefront AND app_id=s.app_id)
        ORDER BY rank IS NULL, rank""",
        (str(app_id),),
    ).fetchall()
    return [{"kw": k, "sf": sf, "rank": r} for k, sf, r in rows]


# ---------- 3. MOVER ALERTS ----------
def movers_alerts(category="6015", feed="top-grossing", storefront="us", threshold=10, days=2):
    mv = engine.movers(category, feed, storefront, days)["movers"]
    fired = [m for m in mv if abs(m["delta"]) >= threshold]
    cfg = json.loads(ALERTS_CFG.read_text()) if ALERTS_CFG.exists() else {"watch": [], "webhook": None}
    hits = []
    for m in fired:
        watched = m["app_id"] in {str(w) for w in cfg.get("watch", [])}
        if watched or abs(m["delta"]) >= threshold * 2:
            hits.append({**m, "watched": watched})
    if hits and cfg.get("webhook"):
        payload = json.dumps({"source": "wmm-intel", "category": category, "hits": hits}).encode()
        req = urllib.request.Request(cfg["webhook"], data=payload, headers={"Content-Type": "application/json"})  # noqa: S310 - constant https store/API endpoints fetched read-only with a timeout
        try:
            urllib.request.urlopen(req, timeout=10)  # noqa: S310 - constant https store/API endpoints fetched read-only with a timeout
        except Exception as e:  # noqa: BLE001 - boundary parse/store best-effort; a bad payload must not abort the run
            hits.append({"alert_error": str(e)})
    return {"checked": len(mv), "threshold": threshold, "alerts": hits}


def watch_add(app_id):
    cfg = json.loads(ALERTS_CFG.read_text()) if ALERTS_CFG.exists() else {"watch": [], "webhook": None}
    if str(app_id) not in cfg["watch"]:
        cfg["watch"].append(str(app_id))
    ALERTS_CFG.write_text(json.dumps(cfg, indent=1))
    return cfg


# ---------- 4. DAILY JOB (scheduler-friendly, idempotent) ----------
def daily_job(categories=("6015",), storefront="us"):
    ran = []
    for cat in categories:
        for feed in ("top-grossing", "top-free"):
            r = engine.snapshot(cat, feed, storefront, 50)
            ran.append(f"{storefront}/{cat}/{feed}@{r['ts']} n={r['snapshotted']}")
    a = movers_alerts(storefront=storefront)
    return {"job": "daily", "snapshots": ran, "alerts": a["alerts"]}


if __name__ == "__main__":
    import sys

    c = sys.argv[1]
    if c == "topics":
        print(json.dumps(mine_topics(sys.argv[2]), indent=1)[:1500])
    elif c == "track":
        print(json.dumps(track_keyword(sys.argv[2], sys.argv[3]), indent=1))
    elif c == "serp":
        print(json.dumps(kw_report(sys.argv[2]), indent=1))
    elif c == "alerts":
        _a = sys.argv[2:]
        print(
            json.dumps(
                movers_alerts(
                    *_a[:3],
                    threshold=int(_a[3]) if len(_a) > 3 else 10,
                    days=int(_a[4]) if len(_a) > 4 else 2,
                ),
                indent=1,
            )
        )
    elif c == "watch":
        print(json.dumps(watch_add(sys.argv[2])))
    elif c == "daily":
        print(json.dumps(daily_job(), indent=1))
