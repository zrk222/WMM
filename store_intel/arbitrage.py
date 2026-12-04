"""arbitrage.py — serplist attack-list generator. Crosses:
  keywords.db SERP table (who ranks 2-8 for your money terms)
  + rival weakness (lifetime ratings, recent review velocity, update staleness)
  + your own tracked app position.
Output: ranked strike list -> reports/arbitrage_DATE.md + JSON. Zero deps."""

import json, sqlite3, pathlib, datetime, math
import engine, audit, ops_enhance

HERE = pathlib.Path(__file__).parent
KW = HERE / "keywords.db"
REPORTS = HERE / "reports"

WEAK_RATINGS = 25_000  # lifetime ratings below this = challengable
STALE_DAYS = 120  # update older than this = dormancy signal
VELOCITY_COOL = 3.0  # reviews/day under this = weak momentum


def _velocity_fast(app_id, sf="us"):
    try:
        rv = audit.reviews(app_id, limit=60)
        import datetime as dt

        ds = [dt.date.fromisoformat(r["when"][:10]) for r in rv if r.get("when")]
        span = max((max(ds) - min(ds)).days, 1) if len(ds) >= 5 else None
        return round(len(ds) / span, 2) if span else None
    except Exception:
        return None


def scan(keyword_app, storefront="us", kws=None, top_n=12):
    kws = kws or []
    con = sqlite3.connect(KW)
    con.execute("CREATE TABLE IF NOT EXISTS serp(ts TEXT, kw TEXT, storefront TEXT, app_id TEXT, rank INTEGER)")
    tracked = {k for (k,) in con.execute("SELECT DISTINCT kw FROM serp WHERE storefront=?", (storefront,))}
    strikes = []
    for kw in kws or sorted(tracked):
        res = engine.search(kw, storefront, 30)
        me = next((i + 1 for i, r in enumerate(res) if str(r["app_id"]) == str(keyword_app)), None)
        for i, r in enumerate(res):
            rank = i + 1
            if rank == me or rank > 8:
                continue
            lid = str(r["app_id"])
            try:
                lm = engine.lookup(lid, storefront)
            except Exception:
                continue
            if not lm.get("app_id"):
                continue
            rc = lm.get("ratings_count") or 0
            upd = (lm.get("updated") or "")[:10]
            stale = (datetime.date.today() - datetime.date.fromisoformat(upd)).days if upd else 9999
            vel = _velocity_fast(lid, storefront) or 0.0
            weak = (rc < WEAK_RATINGS) + (vel < VELOCITY_COOL) + (stale > STALE_DAYS)
            if weak < 2:
                continue
            gap_to_me = (me - rank) if me else None
            strikes.append(
                {
                    "kw": kw,
                    "target_rank": rank,
                    "app_id": lid,
                    "name": lm.get("name"),
                    "lifetime_ratings": rc,
                    "reviews_per_day": vel,
                    "last_updated": upd,
                    "stale_days": stale,
                    "weakness_flags": weak,
                    "you_rank": me,
                    "strike_score": round(weak * 10 + max(8 - rank, 0) + (3 if gap_to_me and gap_to_me <= 2 else 0), 1),
                }
            )
    strikes.sort(key=lambda s: -s["strike_score"])
    strikes = strikes[:top_n]
    REPORTS.mkdir(exist_ok=True)
    fp = REPORTS / f"arbitrage_{datetime.date.today()}_{storefront}.md"
    lines = [
        f"# Serplist Arbitrage — {datetime.date.today()} ({storefront})",
        "",
        f"MONEY APP: {keyword_app}",
        "",
        "| KW | Their rank | App | Ratings | Rev/day | Updated | Weak flags | Strike |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for s in strikes:
        lines.append(
            f"| {s['kw']} | #{s['target_rank']} | {s['name'][:32]} | "
            f"{s['lifetime_ratings']:,} | {s['reviews_per_day']} | "
            f"{s['last_updated']} | {s['weakness_flags']}/3 | {s['strike_score']} |"
        )
    lines += [
        "",
        "## Plays",
        "- Rotating subtitle: weave target kw (≤30 ch) + drop weakest char token",
        "- Promo text A/B: exact-match kw phrases, 48h cycles during velocity push",
        "- Release-note CTA aligning review language to target kw semantics",
        "- Shelf-watch: pierce targets' similar-shelf weekly to detect counter-moves",
    ]
    fp.write_text("\n".join(lines), encoding="utf-8")
    return {"report": str(fp), "strikes": strikes}


if __name__ == "__main__":
    import sys

    sf = sys.argv[1] if len(sys.argv) > 1 else "us"
    app = sys.argv[2] if len(sys.argv) > 2 else None
    kws = sys.argv[3:] or None
    if not app:
        con = sqlite3.connect(KW)
        row = con.execute("SELECT app_id FROM serp ORDER BY ts DESC LIMIT 1").fetchone()
        app = row[0] if row else None
    print(json.dumps(scan(app, sf, kws), indent=1)[:2600])
