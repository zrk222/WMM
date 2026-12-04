"""signals.py — cross-signal decision analytics over accumulated intel.db.
signals market   : genre concentration + churn in charts (HHI, entrants/exits)
signals velocity : rating velocity per app (reviews/day trend = traction proxy)
signals elastic  : rank vs rating-count correlation across a category
signals price    : IAP ladder analytics from web_pierce payloads
signals all      : one composite markdown brief -> reports/signals_DATE.md"""

import datetime
import json
import math
import pathlib
import sqlite3
import statistics

HERE = pathlib.Path(__file__).parent
DB = HERE / "intel.db"


def _con():
    return sqlite3.connect(DB)


# ---------- MARKET STRUCTURE ----------
def market(category="6015", storefront="us", feed="top-grossing"):
    c = _con()
    dates = [
        r[0]
        for r in c.execute(
            """SELECT DISTINCT ts FROM snapshots
        WHERE category=? AND storefront=? AND feed=? ORDER BY ts""",
            (category, storefront, feed),
        )
    ]
    if len(dates) < 2:
        return {"error": "need >=2 snapshot days", "have": len(dates)}
    first, last = dates[0], dates[-1]

    def roster(ts):
        return {
            a: r
            for a, r, _ in c.execute(
                """SELECT app_id,MIN(rank),MAX(ts) FROM snapshots
            WHERE category=? AND storefront=? AND feed=? AND ts=(SELECT MAX(ts) FROM snapshots
            WHERE category=? AND storefront=? AND feed=?) GROUP BY app_id""",
                (category, storefront, feed, category, storefront, feed),
            )
        }

    # HHI concentration on latest chart
    apps = [
        a
        for (a,) in c.execute(
            """SELECT app_id FROM snapshots WHERE ts=
        (SELECT MAX(ts) FROM snapshots WHERE category=? AND storefront=? AND feed=?)""",
            (category, storefront, feed),
        )
    ]
    # share proxy = inverse rank weight
    weights = {
        a: 1
        / (
            c.execute(
                """SELECT MIN(rank) FROM snapshots WHERE ts=(SELECT MAX(ts)
        FROM snapshots WHERE category=:cat AND storefront=:sf AND feed=:fd AND app_id=:a)""",
                {"cat": category, "sf": storefront, "fd": feed, "a": a},
            ).fetchone()[0]
            or 50
        )
        for a in apps
    }
    tot = sum(weights.values())
    hhi = round(sum((w / tot * 100) ** 2 for w in weights.values()), 1)
    old = {
        a
        for (a,) in c.execute(
            """SELECT DISTINCT app_id FROM snapshots WHERE ts<=? AND category=? AND storefront=? AND feed=?""",
            (first, category, storefront, feed),
        )
    }
    new = {
        a
        for (a,) in c.execute(
            """SELECT DISTINCT app_id FROM snapshots WHERE ts>=? AND category=? AND storefront=? AND feed=?""",
            (last, category, storefront, feed),
        )
    }
    return {
        "window_days": (datetime.date.fromisoformat(last[:10]) - datetime.date.fromisoformat(first[:10])).days,
        "rank_weight_concentration_index": hhi,
        "label": "relative index over inverse-rank weights, not market share; no concentrated/contested threshold applies; compare only to this same chart's earlier runs",
        "entrants": len(new - old),
        "exits": len(old - new),
        "churn_pct": round(100 * len(new.symmetric_difference(old)) / max(len(old | new), 1), 1),
        "chart_span": f"{first[:10]} .. {last[:10]}",
    }


# ---------- RATING VELOCITY (traction proxy) ----------
def velocity(app_ids, days_back=7):
    """recent ratings_count slope via two lookup points stored by pierce/web;
    falls back to current reviews RSS ratio vs total."""
    import audit
    import engine

    out = []
    for aid in app_ids:
        rv = []
        try:
            rv = audit.reviews(aid, limit=60)
            if not rv:
                continue
            import dateutil  # noqa
        except Exception:  # noqa: S110, BLE001 - deliberate best-effort skip of malformed rows
            pass
        try:
            import datetime as dt

            dates = [dt.date.fromisoformat(r["when"][:10]) for r in rv if r.get("when")]
            if len(dates) >= 5:
                span = (max(dates) - min(dates)).days or 1
                per_day = round(len(dates) / span, 2)
                lm = engine.lookup(aid)
                total = lm.get("ratings_count") or 0
                out.append(
                    {
                        "app_id": aid,
                        "recent_reviews_per_day": per_day,
                        "lifetime_ratings": total,
                        "momentum_note": "hot" if per_day > 10 else "warm" if per_day > 2 else "cool",
                    }
                )
        except Exception as e:  # noqa: BLE001 - boundary parse/store best-effort; a bad payload must not abort the run
            out.append({"app_id": aid, "err": str(e)[:40]})
    out.sort(key=lambda x: -x.get("recent_reviews_per_day", 0))
    return out


# ---------- PRICE LADDER ANALYTICS ----------
def price_insights():
    """Needs pierce data (experimental, off by default). Labels are ad-hoc heuristics on regex-parsed prices."""
    c = _con()
    try:
        rows = c.execute("SELECT app_id, payload FROM web_pierce ORDER BY ts DESC").fetchall()
    except Exception:  # noqa: BLE001 - boundary parse/store best-effort; a bad payload must not abort the run
        return {"error": "no web_pierce data yet"}
    seen = {}
    for aid, pl in rows:
        d = json.loads(pl)
        seen.setdefault(aid, d)
    out = []
    for aid, d in seen.items():
        lad = d.get("iap_ladder") or []
        if not lad:
            continue
        prices = [p["price"] for p in lad]
        med = statistics.median(prices)
        deciles = [round(q, 2) for q in statistics.quantiles(prices, n=4)] if len(prices) >= 2 else prices
        spread = round(max(prices) - min(prices), 2)
        strategy = "whale-ladder" if spread / max(med, 0.01) > 6 else "flat-menu" if spread < 2 else "classic-tier"
        out.append(
            {
                "app_id": aid,
                "n_skus": len(lad),
                "median": med,
                "quartiles": deciles,
                "spread": spread,
                "strategy_label_heuristic": strategy,
                "entry_price": min(prices),
                "top_price": max(prices),
            }
        )
    return out


# ---------- ELASTICITY: rank vs popularity ----------
def elasticity(category="6015", storefront="us", feed="top-grossing"):
    c = _con()
    rows = c.execute(
        """SELECT app_id, MIN(rank) FROM snapshots WHERE category=? AND
        storefront=? AND feed=? AND ts=(SELECT MAX(ts) FROM snapshots WHERE category=? AND
        storefront=? AND feed=?) GROUP BY app_id""",
        (category, storefront, feed, category, storefront, feed),
    ).fetchall()
    if len(rows) < 8:
        return {"error": "thin chart"}
    import engine

    xs, ys = [], []
    for aid, rank in rows[:20]:
        try:
            rc = float(engine.lookup(aid).get("ratings_count") or 0)
            if rc:
                xs.append(math.log10(rc))
                ys.append(rank)
        except Exception:  # noqa: S110, BLE001 - deliberate best-effort skip of malformed rows
            pass
    if len(xs) < 8:
        return {"error": "lookup yield low"}
    mx, my = statistics.mean(xs), statistics.mean(ys)
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=False))
    var = sum((x - mx) ** 2 for x, x2 in zip(xs, xs, strict=False))
    beta = cov / var if var else 0
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    r = cov / (sx * sy) if sx * sy else 0
    return {
        "pearson_rank_vs_logratings": round(r, 3),
        "beta": round(beta, 2),
        "n": len(xs),
        "note": f"correlation over {len(xs)} apps in one chart snapshot; not causal; rank 1 is best so a negative r means more ratings go with better rank",
    }


def all_signals(category="6015", storefront="us"):
    m = market(category, storefront)
    e = elasticity(category, storefront)
    p = price_insights()
    brief = f"""# Signal Brief {datetime.date.today()}
## Market structure ({category}/{storefront})
{json.dumps(m, indent=1)}
## Rank vs ratings correlation
{json.dumps(e, indent=1)}
## Price ladders
{json.dumps(p, indent=1)[:1600]}"""
    out = HERE / "reports"
    out.mkdir(exist_ok=True)
    (out / f"signals_{datetime.date.today()}.md").write_text(brief, encoding="utf-8")
    return brief[:2000]


if __name__ == "__main__":
    import sys

    c = sys.argv[1] if len(sys.argv) > 1 else "all"
    if c == "market":
        print(json.dumps(market(*(sys.argv[2:4] or ["6015", "us"])), indent=1))
    elif c == "velocity":
        print(json.dumps(velocity(sys.argv[2:]), indent=1))
    elif c == "price":
        print(json.dumps(price_insights(), indent=1))
    elif c == "elastic":
        print(json.dumps(elasticity(*(sys.argv[2:4] or ["6015", "us"])), indent=1))
    elif c == "all":
        print(all_signals(*(sys.argv[2:4] or ["6015", "us"])))
