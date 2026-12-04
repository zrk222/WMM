"""Build WMM growth.save MARKET_RESEARCH packets for the store_intel feeds.

Agent-side only, same pattern as market_packet.py: WMM core never fetches; an
agent collects with the store_intel collectors, passes the output here, and
saves the resulting envelope with the existing growth.save operation. Each
builder emits ONE optional snapshot section (charts, pricing, niche_grid,
alpha_feed, arbitrage, review_topics or corpus) so the store research panel
populates from the latest entry carrying each section.

Honest labelling: chart ranks are Apple marketing-chart positions, price and
elasticity figures are modeled and uncalibrated, niche and strike scores are
unvalidated heuristics, alpha items are third-party discovery input, and the
corpus is third-party reference material under its own name. No builder invents
demand, volume, difficulty or revenue.
"""

import datetime

from market_packet import _source, envelope, lookup_url

FEEDS = ("charts", "pricing", "niche_grid", "alpha_feed", "arbitrage", "review_topics", "corpus")
MAX_CHART_SNAPSHOTS = 2
MAX_CHART_ROWS = 50
MAX_LADDERS = 10
MAX_NICHE_ROWS = 30
MAX_ALPHA_ITEMS = 20
MAX_STRIKES = 12
MAX_TOPICS = 12
MAX_QUICK_WINS = 5
MAX_CORPUS_SCREENS = 24

PRICING_LABEL = (
    "Modeled, uncalibrated estimates from rank-based heuristics and regex-parsed "
    "price pages. Never measured revenue; do not quote as fact or in marketing copy."
)
CORPUS_ATTRIBUTION = "metadata + transform-links only; content © its respective owners"


def _observed(observed_at):
    return observed_at or datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def _base(config, observed, extra_sources):
    """Base snapshot fields every packet shares; phrases and competitors stay empty."""
    store = config["territory"].lower()
    own = str(config["own_listing_excerpt"])[:1000]
    if not own.strip():
        raise ValueError("Provide own_listing_excerpt so the snapshot cites its own listing source")
    sources = [
        _source("own-listing", lookup_url(str(config["app_id"]), store), own, observed, "COMPLETE")
    ] + extra_sources
    return {
        "platform": config.get("platform", "iOS"),
        "locale": config["locale"],
        "territory": config["territory"],
        "observed_at": observed,
        "own_listing": {"excerpt": own, "source_id": "own-listing"},
        "sources": sources,
        "phrases": [],
        "competitors": [],
    }


def _packet(config, observed, snapshot, feed, request_id):
    day = observed[:10].replace("-", "")
    rid = request_id or "%s-%s-%s-%s" % (feed, config["app_id"], config["territory"].lower(), day)
    return {
        "id": rid,
        "manifest_version": 1,
        "kind": "MARKET_RESEARCH",
        "data": {"release": config["release"], "snapshot": snapshot},
    }


def _feed_source(feed, url, summary, observed, coverage="COMPLETE"):
    excerpt = ("%s feed capture: %s" % (feed, summary))[:1000]
    return _source("feed-%s" % feed, url, excerpt, observed, coverage)


def build_charts_packet(
    config: dict, collected: dict, observed_at: str | None = None, request_id: str | None = None
) -> dict:
    """collected: {chart_url, snapshots: [{ts, rows: [{rank, app_id, name, price}]}],
    movers: engine.movers() output or None}."""
    observed = _observed(observed_at)
    snaps = []
    for snap in list(collected.get("snapshots") or [])[:MAX_CHART_SNAPSHOTS]:
        rows = [
            {
                "rank": int(r["rank"]),
                "app_id": str(r["app_id"]),
                "name": str(r["name"])[:120],
                "price": float(r.get("price") or 0),
            }
            for r in list(snap.get("rows") or [])[:MAX_CHART_ROWS]
        ]
        snaps.append({"ts": str(snap["ts"]), "rows": rows})
    if not snaps:
        raise ValueError("Provide at least one chart snapshot; thin windows stay collecting")
    movers = collected.get("movers")
    if movers and not movers.get("movers") and not movers.get("entrants") and not movers.get("exits"):
        movers = None
    source = _feed_source(
        "charts",
        collected["chart_url"],
        "%d dated chart snapshot(s), %d rows latest%s"
        % (len(snaps), len(snaps[-1]["rows"]), "; movers window included" if movers else ""),
        observed,
    )
    snapshot = _base(config, observed, [source])
    snapshot["charts"] = {
        "category": str(collected.get("category", "")),
        "feed": str(collected.get("feed", "")),
        "storefront": str(collected.get("storefront", config["territory"].lower())),
        "snapshots": snaps,
        "movers": movers,
        "source_ids": ["feed-charts"],
    }
    return _packet(config, observed, snapshot, "charts", request_id)


def build_pricing_packet(
    config: dict, collected: dict, observed_at: str | None = None, request_id: str | None = None
) -> dict:
    """collected: {source_url, ladders: signals.price_insights() rows, elasticity:
    signals.elasticity() output or None}."""
    observed = _observed(observed_at)
    ladders = []
    for row in list(collected.get("ladders") or [])[:MAX_LADDERS]:
        ladders.append(
            {
                "app_id": str(row["app_id"]),
                "n_skus": int(row["n_skus"]),
                "median": float(row["median"]),
                "quartiles": [float(q) for q in list(row.get("quartiles") or [])[:6]],
                "spread": float(row["spread"]),
                "entry_price": float(row["entry_price"]),
                "top_price": float(row["top_price"]),
                "strategy_label_heuristic": str(row["strategy_label_heuristic"])[:40],
            }
        )
    elasticity = collected.get("elasticity")
    if isinstance(elasticity, dict) and "error" in elasticity:
        elasticity = None
    if not ladders and elasticity is None:
        raise ValueError("Provide at least one price ladder or an elasticity result")
    source = _feed_source(
        "pricing",
        collected["source_url"],
        "%d price ladder(s)%s" % (len(ladders), " and one rank/ratings correlation" if elasticity else ""),
        observed,
        "PARTIAL" if not ladders else "COMPLETE",
    )
    snapshot = _base(config, observed, [source])
    snapshot["pricing"] = {
        "ladders": ladders,
        "elasticity": elasticity,
        "label": PRICING_LABEL,
        "source_ids": ["feed-pricing"],
    }
    return _packet(config, observed, snapshot, "pricing", request_id)


def build_niche_grid_packet(
    config: dict, collected: dict, observed_at: str | None = None, request_id: str | None = None
) -> dict:
    """collected: {source_url, storefront, feed, rows: niche_grid.grid() ranking rows}."""
    observed = _observed(observed_at)
    rows = []
    for row in list(collected.get("rows") or [])[:MAX_NICHE_ROWS]:
        warming = "error" in row or row.get("status") == "warming"
        rows.append(
            {
                "category": str(row.get("category", "")),
                "name": str(row.get("name", ""))[:80],
                "status": "warming" if warming else "ready",
                "concentration_index": None if warming else row.get("concentration_index"),
                "churn_pct": None if warming else row.get("churn_pct"),
                "entrants": None if warming else row.get("entrants"),
                "exits": None if warming else row.get("exits"),
                "softness": None if warming else row.get("softness"),
                "label_heuristic": None if warming else (str(row.get("label_heuristic") or "")[:40] or None),
            }
        )
    if not rows:
        raise ValueError("Provide at least one niche grid row")
    ready = sum(1 for r in rows if r["status"] == "ready")
    source = _feed_source(
        "niche_grid",
        collected["source_url"],
        "%d categories scanned, %d ready, %d warming" % (len(rows), ready, len(rows) - ready),
        observed,
        "PARTIAL" if ready < len(rows) else "COMPLETE",
    )
    snapshot = _base(config, observed, [source])
    snapshot["niche_grid"] = {
        "storefront": str(collected.get("storefront", config["territory"].lower())),
        "feed": str(collected.get("feed", "top-grossing"))[:40],
        "rows": rows,
        "source_ids": ["feed-niche_grid"],
    }
    return _packet(config, observed, snapshot, "niche_grid", request_id)


def build_alpha_feed_packet(
    config: dict, collected: dict, observed_at: str | None = None, request_id: str | None = None
) -> dict:
    """collected: {source, source_url, collected_at, items: alpha_viral.top() rows}."""
    observed = _observed(observed_at)
    items = []
    for row in list(collected.get("items") or [])[:MAX_ALPHA_ITEMS]:
        items.append(
            {
                "date": str(row.get("date", ""))[:40],
                "views": int(row.get("views") or 0),
                "likes": int(row.get("likes") or 0),
                "shares": int(row.get("shares") or 0),
                "saves": int(row.get("saves") or 0),
                "comments": int(row.get("comments") or 0),
                "outlier": float(row.get("outlier") or 0),
                "hook_text": (str(row.get("hook_text") or "")[:200] or None),
                "sound": (str(row.get("sound") or "")[:120] or None),
                "link": (str(row.get("link") or "") or None),
            }
        )
    if not items:
        raise ValueError("Provide at least one alpha item")
    source = _feed_source(
        "alpha_feed",
        collected["source_url"],
        "%d viral outlier post(s) from %s" % (len(items), collected.get("source", "third-party feed")),
        observed,
    )
    snapshot = _base(config, observed, [source])
    snapshot["alpha_feed"] = {
        "source": str(collected.get("source", "third-party feed"))[:120],
        "collected_at": str(collected.get("collected_at", observed))[:40],
        "items": items,
        "source_ids": ["feed-alpha_feed"],
    }
    return _packet(config, observed, snapshot, "alpha_feed", request_id)


def build_arbitrage_packet(
    config: dict, collected: dict, observed_at: str | None = None, request_id: str | None = None
) -> dict:
    """collected: {source_url, keyword_app, storefront, strikes: arbitrage.scan() rows}."""
    observed = _observed(observed_at)
    strikes = []
    for row in list(collected.get("strikes") or [])[:MAX_STRIKES]:
        strikes.append(
            {
                "kw": str(row["kw"])[:120],
                "target_rank": int(row["target_rank"]),
                "app_id": str(row["app_id"]),
                "name": str(row.get("name") or row["app_id"])[:120],
                "lifetime_ratings": int(row.get("lifetime_ratings") or 0),
                "reviews_per_day": float(row.get("reviews_per_day") or 0),
                "last_updated": (str(row.get("last_updated") or "")[:10] or None),
                "stale_days": int(row.get("stale_days") or 0),
                "weakness_flags": int(row.get("weakness_flags") or 0),
                "you_rank": (int(row["you_rank"]) if row.get("you_rank") else None),
                "strike_score": float(row.get("strike_score") or 0),
            }
        )
    if not strikes:
        raise ValueError("Provide at least one strike; an empty scan means no weak rivals found, not a packet")
    source = _feed_source(
        "arbitrage",
        collected["source_url"],
        "%d weakness-scored rival listing(s) across tracked keywords" % len(strikes),
        observed,
    )
    snapshot = _base(config, observed, [source])
    snapshot["arbitrage"] = {
        "keyword_app": str(collected["keyword_app"]),
        "storefront": str(collected.get("storefront", config["territory"].lower())),
        "strikes": strikes,
        "source_ids": ["feed-arbitrage"],
    }
    return _packet(config, observed, snapshot, "arbitrage", request_id)


def build_review_topics_packet(
    config: dict, collected: dict, observed_at: str | None = None, request_id: str | None = None
) -> dict:
    """collected: {source_url, app_id, window: {from, to}, topics: ops_enhance.mine_topics() output}."""
    observed = _observed(observed_at)
    topics = collected["topics"]
    loves = [
        {"topic": str(t["topic"])[:60], "mentions": int(t["mentions"]), "avg_stars": float(t["avg_stars"])}
        for t in list(topics.get("loves") or [])[:MAX_TOPICS]
    ]
    gripes = [
        {"topic": str(t["topic"])[:60], "mentions": int(t["mentions"]), "avg_stars": float(t["avg_stars"])}
        for t in list(topics.get("gripes") or [])[:MAX_TOPICS]
    ]
    if not loves and not gripes:
        raise ValueError("Provide at least one mined topic")
    source = _feed_source(
        "review_topics",
        collected["source_url"],
        "%d review(s) mined: %d loved topics, %d gripes" % (int(topics.get("sample") or 0), len(loves), len(gripes)),
        observed,
    )
    snapshot = _base(config, observed, [source])
    snapshot["review_topics"] = {
        "app_id": str(collected["app_id"]),
        "sample": int(topics.get("sample") or 0),
        "window": {"from": str(collected["window"]["from"])[:40], "to": str(collected["window"]["to"])[:40]},
        "loves": loves,
        "gripes": gripes,
        "quick_wins": [str(t)[:60] for t in list(topics.get("quick_wins") or [])[:MAX_QUICK_WINS]],
        "source_ids": ["feed-review_topics"],
    }
    return _packet(config, observed, snapshot, "review_topics", request_id)


def build_corpus_packet(
    config: dict, collected: dict, observed_at: str | None = None, request_id: str | None = None
) -> dict:
    """collected: {source_url, stats: corpus stats, last_run, screens: paged rows}."""
    observed = _observed(observed_at)
    stats = collected["stats"]
    screens = [
        {
            "screen_id": str(s["screen_id"])[:80],
            "app_name": (str(s.get("app_name") or "")[:120] or None),
            "first_seen": (str(s.get("first_seen") or "")[:40] or None),
            "last_seen": (str(s.get("last_seen") or "")[:40] or None),
            "source_route": (str(s.get("source_route") or "")[:120] or None),
        }
        for s in list(collected.get("screens") or [])[:MAX_CORPUS_SCREENS]
    ]
    if not screens:
        raise ValueError("Provide at least one corpus screen reference")
    source = _feed_source(
        "corpus",
        collected["source_url"],
        "corpus totals: %d apps, %d screens, %d images"
        % (
            int(stats.get("apps_total") or 0),
            int(stats.get("screens_total") or 0),
            int(stats.get("images_total") or 0),
        ),
        observed,
    )
    snapshot = _base(config, observed, [source])
    snapshot["corpus"] = {
        "source": "UI reference corpus",
        "attribution": CORPUS_ATTRIBUTION,
        "totals": {
            "apps": int(stats.get("apps_total") or 0),
            "screens": int(stats.get("screens_total") or 0),
            "images": int(stats.get("images_total") or 0),
        },
        "last_run": (str(collected.get("last_run") or "")[:40] or None),
        "screens": screens,
        "source_ids": ["feed-corpus"],
    }
    return _packet(config, observed, snapshot, "corpus", request_id)


def pack_envelope(config: dict, packet: dict) -> dict:
    """Input for: python -m mission_control.agent_cli call --origin ... --use-grant"""
    return envelope(config.get("wmm_app_id", ""), packet)


def validate_in_wmm(packet: dict, context: dict) -> dict:
    """Run WMM's own validator when executed inside the WMM repo."""
    from mission_control.market_research import validate_snapshot

    as_of = packet["data"]["snapshot"]["observed_at"]
    return validate_snapshot(packet["data"]["snapshot"], context, as_of)
