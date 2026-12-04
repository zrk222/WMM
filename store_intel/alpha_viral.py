"""alpha_viral.py — viral-creative alpha via SpyTok's public posts endpoint
(discovered in wmm-t-spy REA teardown; unauthenticated surface, politeness-
paced 2s/page, personal-intel use, source attributed in README).
  ingest [pages]      : cursor-walk viral posts -> sqlite
  top [hours] [n]     : freshest outlier-bombs
  hooks [n]           : hook-phrase frequency = what openings are winning now
  sounds [n]          : sound clustering = meme-audio alpha
  shareratio [n]      : shares/views leaders = forwarding-intent formats
"""

import json, sqlite3, pathlib, datetime, time, urllib.request, collections, re, ast

BASE = "https://www.spytok.com/api/frontend/posts?limit=50"
DB = pathlib.Path(__file__).parent / "intel.db"
UA = {"User-Agent": "Mozilla/5.0 Chrome/131", "Accept": "application/json"}


def _init():
    c = sqlite3.connect(DB)
    c.executescript("""CREATE TABLE IF NOT EXISTS viral_posts(
        vid TEXT PRIMARY KEY, ts TEXT, date TEXT, views INTEGER, likes INTEGER,
        shares INTEGER, saves INTEGER, comments INTEGER, outlier REAL,
        hook_text TEXT, sound TEXT, vtype TEXT, vlen INTEGER, link TEXT);
    CREATE INDEX IF NOT EXISTS ix_vp_date ON viral_posts(date);""")
    return c


def _clean_hook(h):
    if not h:
        return ""
    if isinstance(h, str):
        try:
            h = ast.literal_eval(h)
        except Exception:
            return str(h)[:120]
    if isinstance(h, dict):
        return " | ".join(str(v)[:40] for v in h.values() if v)[:140]
    return str(h)[:120]


def ingest(pages=3):
    con = _init()
    ts = datetime.datetime.utcnow().isoformat(timespec="seconds")
    cursor, total = None, 0
    for _ in range(int(pages)):
        url = BASE + (f"&cursor={cursor}" if cursor else "")
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.loads(r.read().decode())
        rows = d.get("posts", [])
        for p in rows:
            con.execute(
                """INSERT OR REPLACE INTO viral_posts
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    str(p.get("id")),
                    ts,
                    (p.get("date") or "")[:19],
                    p.get("views") or 0,
                    p.get("likes") or 0,
                    p.get("shares") or 0,
                    p.get("saves") or 0,
                    p.get("comments") or 0,
                    round(float(p.get("outlierMultiplier") or 0), 2),
                    _clean_hook(p.get("hook")),
                    str(p.get("sound") or ""),
                    str(p.get("type") or ""),
                    int(p.get("videoLength") or 0),
                    str(p.get("link") or ""),
                ),
            )
        con.commit()
        total += len(rows)
        cursor = d.get("nextCursor")
        if not cursor:
            break
        time.sleep(2)
    return {"ingested": total, "pages": pages, "has_more": bool(cursor)}


def _since(hours):
    c = datetime.datetime.utcnow() - datetime.timedelta(hours=float(hours))
    return c.isoformat(timespec="seconds")


def top(hours=48, n=10):
    con = _init()
    rows = con.execute(
        """SELECT vid,date,views,likes,shares,outlier,hook_text,link
        FROM viral_posts WHERE date>=? ORDER BY outlier DESC LIMIT ?""",
        (_since(hours), int(n)),
    ).fetchall()
    return [
        {
            "id": r[0],
            "age_h": round(
                (datetime.datetime.utcnow() - datetime.datetime.fromisoformat(r[1])).total_seconds() / 3600, 1
            )
            if r[1]
            else None,
            "views": r[2],
            "shares": r[4],
            "outlier": r[5],
            "hook": r[6],
            "link": r[7],
        }
        for r in rows
    ]


def hooks(n=15):
    con = _init()
    freq = collections.Counter()
    for (h,) in con.execute("SELECT hook_text FROM viral_posts WHERE hook_text!=''"):
        for tok in re.split(r"[|]", h):
            tok = tok.strip().lower()
            if len(tok) > 6:
                freq[tok] += 1
    return [{"hook_pattern": k, "uses": v} for k, v in freq.most_common(int(n))]


def sounds(n=10):
    con = _init()
    return [
        {"sound": s, "posts_using": c, "avg_views": round(v or 0)}
        for s, c, v in con.execute(
            """SELECT sound, COUNT(*), AVG(views) FROM viral_posts
           WHERE sound!='' GROUP BY sound HAVING COUNT(*)>1
           ORDER BY COUNT(*) DESC, AVG(views) DESC LIMIT ?""",
            (int(n),),
        )
    ]


def shareratio(n=10):
    con = _init()
    rows = con.execute(
        """SELECT vid, views, shares, hook_text, link FROM viral_posts
        WHERE views>5000 ORDER BY CAST(shares AS FLOAT)/MAX(views,1) DESC LIMIT ?""",
        (int(n),),
    ).fetchall()
    return [
        {
            "id": r[0],
            "views": r[1],
            "shares": r[2],
            "share_rate": round(r[2] / max(r[1], 1), 4),
            "hook": r[3],
            "link": r[4],
        }
        for r in rows
    ]


if __name__ == "__main__":
    import sys

    c = sys.argv[1] if len(sys.argv) > 1 else "top"
    if c == "ingest":
        print(json.dumps(ingest(*(sys.argv[2:3] or [3])), indent=1))
    elif c == "top":
        print(json.dumps(top(*(sys.argv[2:4] or [48, 10])), indent=1)[:2200])
    elif c == "hooks":
        print(json.dumps(hooks(*(sys.argv[2:3] or [15])), indent=1))
    elif c == "sounds":
        print(json.dumps(sounds(*(sys.argv[2:3] or [10])), indent=1))
    elif c == "share":
        print(json.dumps(shareratio(*(sys.argv[2:3] or [10])), indent=1))
