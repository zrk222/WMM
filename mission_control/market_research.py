"""Bounded, source-linked market research snapshots; no provider reads or ranking claims."""

import hashlib
import ipaddress
import math
import re
from datetime import timedelta
from itertools import product
from urllib.parse import urlsplit

from .common import Invalid, digest, iso_time, required
from .pmf_contract import exact, hashed

MAX_SOURCES, MAX_PHRASES, MAX_COMPETITORS = 20, 50, 10
MAX_EXCERPT, MAX_PHRASE, MAX_BYTES = 1000, 120, 65536
METRIC_NAMES = ("search_volume", "rank", "difficulty")
MAX_INTENT_CLUSTERS = 10
EVIDENCE_ROLES = ("demand", "competitive_gap", "app_proof")
SECTION_KINDS = ("charts", "pricing", "niche_grid", "alpha_feed", "arbitrage", "review_topics", "corpus")
MAX_SECTION_ROWS = 30
MAX_SECTION_TEXT = 300
SOURCE_MAX_AGE = timedelta(days=90)


def next_intent_action(missing: list[str], platform: str) -> tuple[str, str]:
    """Choose one actionable next step without claiming demand or granting authority."""
    if "current_listing" in missing:
        return "REFRESH_LISTING", "Capture the current localized listing and attach its date and storefront."
    if "app_proof" in missing:
        return "VERIFY_PRODUCT_FIT", "Attach a current product screen or tested flow that proves the promised use case."
    if "demand" in missing:
        if platform == "iOS":
            return (
                "COLLECT_QUERY_EVIDENCE",
                "Record this query in the selected storefront or read its Apple Ads search-term report. "
                "Label observed organic position and paid queries separately; neither is total search volume.",
            )
        return (
            "COLLECT_QUERY_EVIDENCE",
            "Record the exact queries in the selected storefront and attach the dated source. "
            "Label observed position separately from any paid or inferred demand.",
        )
    if "competitive_gap" in missing:
        return (
            "COMPARE_LISTINGS",
            "Compare the first screen and listing promise with a current alternative serving the same intent.",
        )
    if "distinct_evidence" in missing:
        return (
            "SEPARATE_EVIDENCE",
            "Attach distinct evidence for query demand, competitor positioning, and proof in this app.",
        )
    if "test_hypothesis" in missing:
        return "DRAFT_ONE_TEST", "Draft one change and state which measurable user action it is intended to improve."
    return (
        "REVIEW_ONE_TEST",
        "Review the proposed change and freeze one control, metric, sample and stop rule before seeking approval.",
    )


def _phrase(value):
    return " ".join(re.findall(r"[^\W_]+", required(value, "Phrase", MAX_PHRASE).casefold(), re.UNICODE))


def _normalize_excerpt(value):
    return " ".join(re.findall(r"[^\W_]+", value.casefold(), re.UNICODE))


def _url(value):
    value = required(value, "Source URL", 2048)
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ""
        port = parsed.port
        ipaddress.ip_address(host)
    except ValueError:
        try:
            parsed = urlsplit(value)
            host = parsed.hostname or ""
            port = parsed.port
        except (ValueError, TypeError, AttributeError) as exc:
            raise Invalid("Source URL is malformed") from exc
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise Invalid("Source URL host must be a public DNS name")
    else:
        raise Invalid("Source URL host must be a public DNS name")
    if (
        parsed.scheme != "https"
        or not host
        or parsed.username
        or parsed.password
        or port not in (None, 443)
        or host.casefold() in ("localhost",)
        or host.casefold().endswith((".local", ".internal"))
    ):
        raise Invalid("Source URL must use public HTTPS without credentials or a custom port")
    return value


def _stamp(value, observed_at, label):
    parsed = iso_time(value)
    if parsed > iso_time(observed_at):
        raise Invalid(label + " cannot be in the future")
    return parsed


def _contains(haystack, needle):
    return bool(needle and re.search(r"(?:^|\s)" + re.escape(needle) + r"(?:$|\s)", haystack))


def _unique_rows(rows, cap, label):
    if not isinstance(rows, list) or len(rows) > cap:
        raise Invalid(label + " exceeds its bounded row count")
    return rows


def validate_snapshot(value, context, as_of):
    """Validate exact app scope, source lineage and all user-provided assertions."""
    fields = {"platform", "locale", "territory", "observed_at", "own_listing", "sources", "phrases", "competitors"}
    if isinstance(value, dict) and "intent_clusters" in value:
        fields.add("intent_clusters")
    sections = [key for key in SECTION_KINDS if isinstance(value, dict) and key in value]
    fields.update(sections)
    exact(value, fields)
    if value["platform"] not in ("iOS", "Android"):
        raise Invalid("Platform must be iOS or Android")
    if value["locale"] != context.get("locale") or not context.get("locale"):
        raise Invalid("Market research locale must match the configured app locale")
    if not isinstance(value["territory"], str) or not re.fullmatch(r"[A-Z]{2}", value["territory"]):
        raise Invalid("Territory must be a two-letter uppercase country code")
    observed = _stamp(value["observed_at"], as_of, "Observation date")
    try:
        import json

        encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    except (TypeError, ValueError) as exc:
        raise Invalid("Snapshot must contain finite JSON values") from exc
    if len(encoded) > MAX_BYTES:
        raise Invalid("Market research snapshot exceeds 64 KiB")

    sources = _unique_rows(value["sources"], MAX_SOURCES, "Sources")
    source_ids = set()
    normalized_sources = []
    for src in sources:
        exact(src, {"id", "url", "sha256", "retrieved_at", "coverage", "excerpt"})
        sid = required(src["id"], "Source ID", 80)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,79}", sid) or sid in source_ids:
            raise Invalid("Source IDs must be unique bounded identifiers")
        source_ids.add(sid)
        url = _url(src["url"])
        hashed(src["sha256"])
        retrieved = _stamp(src["retrieved_at"], observed.isoformat(), "Source retrieval date")
        coverage = src["coverage"]
        if coverage not in ("COMPLETE", "PARTIAL", "NO_RESULTS"):
            raise Invalid("Source coverage must be COMPLETE, PARTIAL, or NO_RESULTS")
        excerpt = src["excerpt"]
        if not isinstance(excerpt, str) or len(excerpt) > MAX_EXCERPT:
            raise Invalid("Source excerpt exceeds 1000 characters")
        if excerpt and hashlib.sha256(excerpt.encode()).hexdigest() != src["sha256"]:
            raise Invalid("Source excerpt does not match its SHA-256")
        normalized_sources.append(dict(src, id=sid, url=url, retrieved_at=retrieved.isoformat()))

    phrases = _unique_rows(value["phrases"], MAX_PHRASES, "Phrases")
    phrase_ids, canonical_phrases = set(), set()
    normalized_phrases = []
    for row in phrases:
        exact(row, {"id", "phrase", "source_ids", "observed", "inferred", "metrics"})
        pid = required(row["id"], "Phrase ID", 80)
        phrase = required(row["phrase"], "Phrase", MAX_PHRASE)
        canonical = _phrase(phrase)
        if not canonical or pid in phrase_ids or canonical in canonical_phrases:
            raise Invalid("Phrase IDs and normalized phrases must be unique and nonempty")
        phrase_ids.add(pid)
        canonical_phrases.add(canonical)
        refs = row["source_ids"]
        if (
            not isinstance(refs, list)
            or len(refs) > MAX_SOURCES
            or len(refs) != len(set(refs))
            or any(ref not in source_ids for ref in refs)
        ):
            raise Invalid("Phrase source IDs must refer to unique sources in this snapshot")
        exact(row["observed"], {"demand_signal", "competitor_position"})
        for key in ("demand_signal", "competitor_position"):
            observed_value = row["observed"][key]
            if observed_value is not None and (not isinstance(observed_value, str) or len(observed_value) > 500):
                raise Invalid("Observed phrase fields must be short operator-supplied text or null")
        exact(row["inferred"], {"intent", "relevance"})
        intent = row["inferred"]["intent"]
        if intent is not None and (not isinstance(intent, str) or len(intent) > 500):
            raise Invalid("Analyst intent must be text or null")
        relevance = row["inferred"]["relevance"]
        if relevance is not None and (
            isinstance(relevance, bool)
            or not isinstance(relevance, (float, int))
            or not math.isfinite(relevance)
            or not 0 <= relevance <= 1
        ):
            raise Invalid("Analyst relevance must be a finite fraction from 0 to 1")
        metrics = row["metrics"]
        exact(metrics, set(METRIC_NAMES))
        clean_metrics = {}
        for name in METRIC_NAMES:
            metric = metrics[name]
            if metric is None:
                clean_metrics[name] = None
                continue
            exact(metric, {"value", "source_id"})
            number = metric["value"]
            if (
                isinstance(number, bool)
                or not isinstance(number, (int, float))
                or not math.isfinite(number)
                or number < 0
            ):
                raise Invalid("Sourced metrics must be finite nonnegative numbers")
            if metric["source_id"] not in refs:
                raise Invalid("Every supplied metric must cite this phrase's source ID")
            clean_metrics[name] = dict(
                value=number, source_id=metric["source_id"], provenance="OPERATOR_ASSERTION", provider_verified=False
            )
        normalized_phrases.append(
            dict(
                id=pid,
                phrase=phrase,
                normalized_phrase=canonical,
                source_ids=refs,
                observed=dict(row["observed"], provenance="OPERATOR_SUPPLIED"),
                inferred=dict(row["inferred"], provenance="ANALYST_INFERRED"),
                metrics=clean_metrics,
            )
        )

    competitors = _unique_rows(value["competitors"], MAX_COMPETITORS, "Competitors")
    competitor_ids, comp_normalized = set(), []
    for comp in competitors:
        exact(comp, {"id", "name", "listing_excerpt", "source_id"})
        cid = required(comp["id"], "Competitor ID", 80)
        if cid in competitor_ids or comp["source_id"] not in source_ids:
            raise Invalid("Competitor IDs must be unique and source must belong to the snapshot")
        competitor_ids.add(cid)
        excerpt = comp["listing_excerpt"]
        if not isinstance(excerpt, str) or len(excerpt) > MAX_EXCERPT:
            raise Invalid("Competitor listing excerpt exceeds 1000 characters")
        if excerpt and comp["source_id"] not in source_ids:
            raise Invalid("Competitor listing excerpt requires a source")
        comp_normalized.append(
            dict(
                id=cid,
                name=required(comp["name"], "Competitor name", 120),
                listing_excerpt=excerpt,
                source_id=comp["source_id"],
            )
        )

    own = value["own_listing"]
    exact(own, {"excerpt", "source_id"})
    if not isinstance(own["excerpt"], str) or len(own["excerpt"]) > MAX_EXCERPT or own["source_id"] not in source_ids:
        raise Invalid("Own listing excerpt must be bounded and cite a snapshot source")
    if "intent_clusters" in value:
        value = dict(
            value, intent_clusters=_validate_intent_clusters(value["intent_clusters"], normalized_phrases, source_ids)
        )
    normalized_sections = {key: _validate_section(key, value[key], source_ids) for key in sections}
    return dict(
        value,
        **normalized_sections,
        observed_at=observed.isoformat(),
        sources=normalized_sources,
        phrases=normalized_phrases,
        competitors=[dict(row, provenance="OPERATOR_SUPPLIED") for row in comp_normalized],
        own_listing=dict(own, provenance="OPERATOR_SUPPLIED"),
    )


def _cluster_refs(value, allowed, label):
    if (
        not isinstance(value, list)
        or len(value) > len(allowed)
        or any(not isinstance(ref, str) or ref not in allowed for ref in value)
        or len(set(value)) != len(value)
    ):
        raise Invalid(label + " must contain unique references from this snapshot")
    return value


def _validate_intent_clusters(rows, phrases, source_ids):
    phrase_sources = {row["id"]: set(row["source_ids"]) for row in phrases}
    result, ids, intents, assigned = [], set(), set(), set()
    for row in _unique_rows(rows, MAX_INTENT_CLUSTERS, "Intent clusters"):
        exact(row, {"id", "intent", "phrase_ids", "evidence", "test"})
        cid = required(row["id"], "Cluster ID", 80)
        intent = required(row["intent"], "Buyer intent", 160)
        key = _normalize_excerpt(intent)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,79}", cid) or cid in ids:
            raise Invalid("Intent cluster IDs must be unique bounded identifiers")
        if not key or key in intents:
            raise Invalid("Buyer intents must be distinct")
        refs = _cluster_refs(row["phrase_ids"], phrase_sources, "Cluster phrases")
        if not refs or assigned.intersection(refs):
            raise Invalid("Each cluster needs phrases; a phrase may belong to only one cluster")
        exact(row["evidence"], EVIDENCE_ROLES)
        evidence = {role: _cluster_refs(row["evidence"][role], source_ids, role) for role in EVIDENCE_ROLES}
        if set(evidence["demand"]).difference(set().union(*(phrase_sources[ref] for ref in refs))):
            raise Invalid("Demand evidence must be linked to a phrase in this cluster")
        test = row["test"]
        if test is not None:
            exact(test, {"change", "hypothesis"})
            test = dict(
                change=required(test["change"], "One proposed change", 500),
                hypothesis=required(test["hypothesis"], "Test hypothesis", 500),
            )
        result.append(dict(id=cid, intent=intent, phrase_ids=refs, evidence=evidence, test=test))
        ids.add(cid)
        intents.add(key)
        assigned.update(refs)
    return result


def _section_number(value: object, label: str, minimum: float | None = 0, maximum: float | None = None) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise Invalid(label + " must be a finite number")
    if minimum is not None and value < minimum:
        raise Invalid(label + " must not be below %s" % minimum)
    if maximum is not None and value > maximum:
        raise Invalid(label + " must not exceed %s" % maximum)
    return value


def _section_text(value, label, limit=MAX_SECTION_TEXT, allow_none=True):
    if value is None and allow_none:
        return None
    if not isinstance(value, str) or len(value) > limit:
        raise Invalid(label + " must be bounded text")
    return value


def _section_refs(value, source_ids, label):
    if (
        not isinstance(value, list)
        or not value
        or len(value) > MAX_SOURCES
        or len(set(value)) != len(value)
        or any(not isinstance(ref, str) or ref not in source_ids for ref in value)
    ):
        raise Invalid(label + " must cite unique sources from this snapshot")
    return value


def _chart_row(row, label):
    exact(row, {"rank", "app_id", "name", "price"})
    return dict(
        rank=int(_section_number(row["rank"], label + " rank", minimum=1)),
        app_id=required(str(row["app_id"]), label + " app id", 20),
        name=required(row["name"], label + " name", 120),
        price=_section_number(row["price"], label + " price"),
    )


def _chart_move(row, label, fields):
    exact(row, fields)
    out: dict[str, object] = {
        "app_id": required(str(row["app_id"]), label + " app id", 20),
        "name": required(row["name"], label + " name", 120),
    }
    for key in ("rank_then", "rank_now", "delta"):
        if key in fields:
            value = row[key]
            out[key] = None if value is None else _section_number(value, label + " " + key, minimum=None)
    return out


def _validate_charts(section, source_ids):
    exact(section, {"category", "feed", "storefront", "snapshots", "movers", "source_ids"})
    snapshots = []
    for snap in _unique_rows(section["snapshots"], 4, "Chart snapshots"):
        exact(snap, {"ts", "rows"})
        snapshots.append(
            dict(
                ts=required(snap["ts"], "Chart snapshot time", 40),
                rows=[_chart_row(row, "Chart row") for row in _unique_rows(snap["rows"], 60, "Chart rows")],
            )
        )
    movers = section["movers"]
    if movers is not None:
        exact(movers, {"window_days", "from", "to", "movers", "entrants", "exits"})
        movers = dict(
            window_days=int(_section_number(movers["window_days"], "Mover window", minimum=1, maximum=365)),
            **{
                "from": required(movers["from"], "Mover window start", 40),
                "to": required(movers["to"], "Mover window end", 40),
            },
            movers=[
                _chart_move(row, "Chart mover", {"app_id", "name", "rank_then", "rank_now", "delta"})
                for row in _unique_rows(movers["movers"], 25, "Chart movers")
            ],
            entrants=[
                _chart_move(row, "Chart entrant", {"app_id", "name", "rank_now"})
                for row in _unique_rows(movers["entrants"], 25, "Chart entrants")
            ],
            exits=[
                _chart_move(row, "Chart exit", {"app_id", "name", "rank_then"})
                for row in _unique_rows(movers["exits"], 25, "Chart exits")
            ],
        )
    return dict(
        category=required(section["category"], "Chart category", 8),
        feed=required(section["feed"], "Chart feed", 40),
        storefront=required(section["storefront"], "Chart storefront", 8),
        snapshots=snapshots,
        movers=movers,
        source_ids=_section_refs(section["source_ids"], source_ids, "Chart sources"),
        provenance="OPERATOR_SUPPLIED",
    )


def _validate_pricing(section, source_ids):
    exact(section, {"ladders", "elasticity", "label", "source_ids"})
    ladders = []
    for row in _unique_rows(section["ladders"], 10, "Price ladders"):
        exact(
            row,
            {
                "app_id",
                "n_skus",
                "median",
                "quartiles",
                "spread",
                "entry_price",
                "top_price",
                "strategy_label_heuristic",
            },
        )
        ladders.append(
            dict(
                app_id=required(str(row["app_id"]), "Ladder app id", 20),
                n_skus=int(_section_number(row["n_skus"], "Ladder SKU count")),
                median=_section_number(row["median"], "Ladder median"),
                quartiles=[
                    _section_number(q, "Ladder quartile") for q in _unique_rows(row["quartiles"], 6, "Ladder quartiles")
                ],
                spread=_section_number(row["spread"], "Ladder spread"),
                entry_price=_section_number(row["entry_price"], "Ladder entry price"),
                top_price=_section_number(row["top_price"], "Ladder top price"),
                strategy_label_heuristic=required(row["strategy_label_heuristic"], "Ladder strategy label", 40),
            )
        )
    elasticity = section["elasticity"]
    if elasticity is not None:
        exact(elasticity, {"pearson_rank_vs_logratings", "beta", "n", "note"})
        elasticity = dict(
            pearson_rank_vs_logratings=_section_number(
                elasticity["pearson_rank_vs_logratings"], "Elasticity correlation", minimum=-1, maximum=1
            ),
            beta=_section_number(elasticity["beta"], "Elasticity beta", minimum=None),
            n=int(_section_number(elasticity["n"], "Elasticity sample")),
            note=required(elasticity["note"], "Elasticity note", 500),
        )
    return dict(
        ladders=ladders,
        elasticity=elasticity,
        label=required(section["label"], "Pricing model label", 500),
        source_ids=_section_refs(section["source_ids"], source_ids, "Pricing sources"),
        provenance="MODELED_UNCALIBRATED",
    )


def _validate_niche_grid(section, source_ids):
    exact(section, {"storefront", "feed", "rows", "source_ids"})
    rows = []
    for row in _unique_rows(section["rows"], MAX_SECTION_ROWS, "Niche grid rows"):
        exact(
            row,
            {
                "category",
                "name",
                "status",
                "concentration_index",
                "churn_pct",
                "entrants",
                "exits",
                "softness",
                "label_heuristic",
            },
        )
        status = row["status"]
        if status not in ("ready", "warming"):
            raise Invalid("Niche row status must be ready or warming")
        rows.append(
            dict(
                category=required(row["category"], "Niche category", 8),
                name=required(row["name"], "Niche name", 80),
                status=status,
                concentration_index=None
                if row["concentration_index"] is None
                else _section_number(row["concentration_index"], "Niche concentration"),
                churn_pct=None
                if row["churn_pct"] is None
                else _section_number(row["churn_pct"], "Niche churn", maximum=100),
                entrants=None if row["entrants"] is None else int(_section_number(row["entrants"], "Niche entrants")),
                exits=None if row["exits"] is None else int(_section_number(row["exits"], "Niche exits")),
                softness=None
                if row["softness"] is None
                else _section_number(row["softness"], "Niche softness", minimum=None),
                label_heuristic=_section_text(row["label_heuristic"], "Niche heuristic label", 40),
            )
        )
    return dict(
        storefront=required(section["storefront"], "Niche storefront", 8),
        feed=required(section["feed"], "Niche feed", 40),
        rows=rows,
        source_ids=_section_refs(section["source_ids"], source_ids, "Niche grid sources"),
        provenance="HEURISTIC_UNVALIDATED",
    )


def _validate_alpha_feed(section, source_ids):
    exact(section, {"source", "collected_at", "items", "source_ids"})
    items = []
    for row in _unique_rows(section["items"], 20, "Alpha feed items"):
        exact(row, {"date", "views", "likes", "shares", "saves", "comments", "outlier", "hook_text", "sound", "link"})
        link = row["link"]
        items.append(
            dict(
                date=required(row["date"], "Alpha item date", 40),
                views=_section_number(row["views"], "Alpha views"),
                likes=_section_number(row["likes"], "Alpha likes"),
                shares=_section_number(row["shares"], "Alpha shares"),
                saves=_section_number(row["saves"], "Alpha saves"),
                comments=_section_number(row["comments"], "Alpha comments"),
                outlier=_section_number(row["outlier"], "Alpha outlier score"),
                hook_text=_section_text(row["hook_text"], "Alpha hook", 200),
                sound=_section_text(row["sound"], "Alpha sound", 120),
                link=None if link in (None, "") else _url(link),
            )
        )
    return dict(
        source=required(section["source"], "Alpha source name", 120),
        collected_at=required(section["collected_at"], "Alpha collection time", 40),
        items=items,
        source_ids=_section_refs(section["source_ids"], source_ids, "Alpha feed sources"),
        provenance="THIRD_PARTY_DISCOVERY_INPUT",
    )


def _validate_arbitrage(section, source_ids):
    exact(section, {"keyword_app", "storefront", "strikes", "source_ids"})
    strikes = []
    for row in _unique_rows(section["strikes"], 12, "Arbitrage strikes"):
        exact(
            row,
            {
                "kw",
                "target_rank",
                "app_id",
                "name",
                "lifetime_ratings",
                "reviews_per_day",
                "last_updated",
                "stale_days",
                "weakness_flags",
                "you_rank",
                "strike_score",
            },
        )
        strikes.append(
            dict(
                kw=required(row["kw"], "Strike keyword", 120),
                target_rank=int(_section_number(row["target_rank"], "Strike rank", minimum=1)),
                app_id=required(str(row["app_id"]), "Strike app id", 20),
                name=required(row["name"], "Strike name", 120),
                lifetime_ratings=_section_number(row["lifetime_ratings"], "Strike ratings"),
                reviews_per_day=_section_number(row["reviews_per_day"], "Strike velocity"),
                last_updated=_section_text(row["last_updated"], "Strike update date", 10),
                stale_days=_section_number(row["stale_days"], "Strike staleness"),
                weakness_flags=int(_section_number(row["weakness_flags"], "Strike weakness flags", maximum=3)),
                you_rank=None
                if row["you_rank"] is None
                else int(_section_number(row["you_rank"], "Own rank", minimum=1)),
                strike_score=_section_number(row["strike_score"], "Strike score"),
            )
        )
    return dict(
        keyword_app=required(str(section["keyword_app"]), "Tracked app id", 20),
        storefront=required(section["storefront"], "Strike storefront", 8),
        strikes=strikes,
        source_ids=_section_refs(section["source_ids"], source_ids, "Arbitrage sources"),
        provenance="HEURISTIC_UNVALIDATED",
    )


def _topic_row(row, label):
    exact(row, {"topic", "mentions", "avg_stars"})
    return dict(
        topic=required(row["topic"], label + " topic", 60),
        mentions=int(_section_number(row["mentions"], label + " mentions", minimum=1)),
        avg_stars=_section_number(row["avg_stars"], label + " stars", maximum=5),
    )


def _validate_review_topics(section, source_ids):
    exact(section, {"app_id", "sample", "window", "loves", "gripes", "quick_wins", "source_ids"})
    exact(section["window"], {"from", "to"})
    return dict(
        app_id=required(str(section["app_id"]), "Reviewed app id", 20),
        sample=int(_section_number(section["sample"], "Review sample")),
        window=dict(
            **{
                "from": required(section["window"]["from"], "Review window start", 40),
                "to": required(section["window"]["to"], "Review window end", 40),
            }
        ),
        loves=[_topic_row(row, "Loved") for row in _unique_rows(section["loves"], 12, "Loved topics")],
        gripes=[_topic_row(row, "Gripe") for row in _unique_rows(section["gripes"], 12, "Gripe topics")],
        quick_wins=[required(topic, "Quick win", 60) for topic in _unique_rows(section["quick_wins"], 5, "Quick wins")],
        source_ids=_section_refs(section["source_ids"], source_ids, "Review topic sources"),
        provenance="OPERATOR_SUPPLIED",
    )


def _validate_corpus(section, source_ids):
    exact(section, {"source", "attribution", "totals", "last_run", "screens", "source_ids"})
    exact(section["totals"], {"apps", "screens", "images"})
    screens = []
    for row in _unique_rows(section["screens"], 24, "Corpus screens"):
        exact(row, {"screen_id", "app_name", "first_seen", "last_seen", "source_route"})
        screens.append(
            dict(
                screen_id=required(row["screen_id"], "Corpus screen id", 80),
                app_name=_section_text(row["app_name"], "Corpus app name", 120),
                first_seen=_section_text(row["first_seen"], "Corpus first seen", 40),
                last_seen=_section_text(row["last_seen"], "Corpus last seen", 40),
                source_route=_section_text(row["source_route"], "Corpus route", 120),
            )
        )
    return dict(
        source=required(section["source"], "Corpus source name", 40),
        attribution=required(section["attribution"], "Corpus attribution", 200),
        totals={
            key: int(_section_number(section["totals"][key], "Corpus " + key)) for key in ("apps", "screens", "images")
        },
        last_run=_section_text(section["last_run"], "Corpus last run", 40),
        screens=screens,
        source_ids=_section_refs(section["source_ids"], source_ids, "Corpus sources"),
        provenance="THIRD_PARTY_REFERENCE",
    )


def _validate_section(kind, section, source_ids):
    if not isinstance(section, dict):
        raise Invalid("Saved feed sections must be objects")
    if kind == "charts":
        return _validate_charts(section, source_ids)
    if kind == "pricing":
        return _validate_pricing(section, source_ids)
    if kind == "niche_grid":
        return _validate_niche_grid(section, source_ids)
    if kind == "alpha_feed":
        return _validate_alpha_feed(section, source_ids)
    if kind == "arbitrage":
        return _validate_arbitrage(section, source_ids)
    if kind == "review_topics":
        return _validate_review_topics(section, source_ids)
    if kind == "corpus":
        return _validate_corpus(section, source_ids)
    raise Invalid("Choose a supported research feed section")


def _intent_opportunities(snapshot, as_of):
    sources = {row["id"]: row for row in snapshot["sources"]}
    cutoff = iso_time(as_of) - SOURCE_MAX_AGE
    eligible = {
        sid: src["sha256"]
        for sid, src in sources.items()
        if src["coverage"] == "COMPLETE" and src["excerpt"].strip() and iso_time(src["retrieved_at"]) >= cutoff
    }
    phrases = {row["id"]: row["phrase"] for row in snapshot["phrases"]}
    opportunities = []
    for cluster in snapshot.get("intent_clusters", []):
        support = {
            role: sorted({eligible[sid] for sid in refs if sid in eligible})
            for role, refs in cluster["evidence"].items()
        }
        missing = [role for role in EVIDENCE_ROLES if not support[role]]
        if not missing and not any(
            len(set(group)) == len(EVIDENCE_ROLES) for group in product(*(support[role] for role in EVIDENCE_ROLES))
        ):
            missing.append("distinct_evidence")
        if snapshot["own_listing"]["source_id"] not in eligible or not snapshot["own_listing"]["excerpt"].strip():
            missing.append("current_listing")
        if cluster["test"] is None:
            missing.append("test_hypothesis")
        action_code, action_text = next_intent_action(missing, snapshot["platform"])
        opportunities.append(
            dict(
                cluster,
                phrases=[phrases[ref] for ref in cluster["phrase_ids"]],
                status="COLLECT_EVIDENCE" if missing else "REVIEW_TEST",
                missing=missing,
                next_action_code=action_code,
                next_action=action_text,
                evidence_status="OPERATOR_SUPPLIED",
                organic_demand_verified=False,
            )
        )
    return sorted(opportunities, key=lambda row: (len(row["missing"]), row["id"]))


def analyze_snapshot(snapshot, as_of):
    """Derive reproducible advisory coverage and copy-test candidates only."""
    sources = snapshot["sources"]
    stale = any(iso_time(as_of) - iso_time(src["retrieved_at"]) > SOURCE_MAX_AGE for src in sources)
    coverage_states = {s["coverage"] for s in sources}
    if not snapshot["phrases"] or coverage_states == {"NO_RESULTS"}:
        state, action = "NO_RESULTS", "Capture a broader query"
    elif stale:
        state, action = "STALE", "Capture current source evidence for this app locale"
    elif "PARTIAL" in coverage_states or "NO_RESULTS" in coverage_states:
        state, action = "PARTIAL", "Complete the source capture before comparing candidates"
    else:
        state, action = "OBSERVED", "Review the sourced candidates with a localized reviewer"

    own = _normalize_excerpt(snapshot["own_listing"]["excerpt"])
    competitor_text = [(c["id"], _normalize_excerpt(c["listing_excerpt"])) for c in snapshot["competitors"]]
    candidates = []
    phrase_results = []
    observed_phrase_count = 0
    for row in snapshot["phrases"]:
        sourced = bool(row["source_ids"])
        observed_phrase_count += int(sourced)
        overlap = _contains(own, row["normalized_phrase"])
        overlaps = [cid for cid, text in competitor_text if _contains(text, row["normalized_phrase"])]
        phrase_results.append(
            dict(
                id=row["id"],
                phrase=row["phrase"],
                normalized_phrase=row["normalized_phrase"],
                source_ids=row["source_ids"],
                observed=row["observed"],
                inferred=row["inferred"],
                metrics=row["metrics"],
                own_listing_overlap=overlap,
                competitor_ids=overlaps,
            )
        )
        if sourced and (overlap or overlaps or row["inferred"]["relevance"] is not None):
            why = (
                "Phrase occurs in supplied own listing"
                if overlap
                else (
                    "Phrase occurs in supplied competitor listing"
                    if overlaps
                    else "Analyst supplied relevance hypothesis"
                )
            )
            candidates.append(
                dict(
                    phrase=row["phrase"],
                    reason=why,
                    own_listing_overlap=overlap,
                    competitor_ids=overlaps,
                    suggested_test="Review a localized listing copy test",
                    metrics=row["metrics"],
                )
            )
    candidates.sort(
        key=lambda item: (not bool(item["competitor_ids"]), not item["own_listing_overlap"], item["phrase"].casefold())
    )
    return dict(
        state=state,
        status=state,
        next_action=action,
        coverage=dict(
            phrases=len(snapshot["phrases"]),
            sourced_phrases=observed_phrase_count,
            fraction=(observed_phrase_count / len(snapshot["phrases"]) if snapshot["phrases"] else None),
            source_count=len(sources),
            source_states={
                key: sum(s["coverage"] == key for s in sources) for key in ("COMPLETE", "PARTIAL", "NO_RESULTS")
            },
            normalized_unique_phrases=len({p["normalized_phrase"] for p in snapshot["phrases"]}),
        ),
        candidates=candidates[:25],
        intent_opportunities=_intent_opportunities(snapshot, as_of),
        provider_verified=False,
        outcomes_verified=False,
        external_writes=False,
        phrase_results=phrase_results,
        own_listing=snapshot["own_listing"],
        competitors=snapshot["competitors"],
        source_provenance="OPERATOR_SUPPLIED_SOURCE_SNAPSHOT",
        organic_rank_inferred=False,
        paid_counts_used=False,
        scope="Supplied source snapshots and analyst hypotheses only; no organic demand, ranking, growth, paid performance or causal outcome is inferred.",
        source_hash=digest(snapshot),
    )


def market_research_readout(data, as_of):
    """Mark aged source snapshots stale while preserving their content and assertions."""
    snapshot = validate_snapshot(data["snapshot"], {"locale": data["snapshot"]["locale"]}, as_of)
    return analyze_snapshot(snapshot, as_of)


def agent_contract():
    """Return exact caller schema and a compact valid-shaped fixture template."""
    from .marketing_ontology import ontology

    return {
        "marketing_ontology_sha256": ontology()["ontology_sha256"],
        "kind": "MARKET_RESEARCH",
        "entry_fields": {
            "release": "current configured release",
            "snapshot": {
                "platform": "iOS|Android",
                "locale": "must equal app locale",
                "territory": "US",
                "observed_at": "timezone-bearing ISO timestamp",
                "own_listing": {"excerpt": "supplied listing text", "source_id": "src-1"},
                "sources": [
                    {
                        "id": "src-1",
                        "url": "https://example.com/report",
                        "sha256": "64 lowercase hex chars",
                        "retrieved_at": "timezone-bearing ISO timestamp",
                        "coverage": "COMPLETE|PARTIAL|NO_RESULTS",
                        "excerpt": "captured evidence, max 1000 chars",
                    }
                ],
                "phrases": [
                    {
                        "id": "phrase-1",
                        "phrase": "bounded search phrase",
                        "source_ids": ["src-1"],
                        "observed": {"demand_signal": None, "competitor_position": None},
                        "inferred": {"intent": None, "relevance": None},
                        "metrics": {name: None for name in METRIC_NAMES},
                    }
                ],
                "competitors": [
                    {
                        "id": "competitor-1",
                        "name": "Competitor",
                        "listing_excerpt": "supplied listing text",
                        "source_id": "src-1",
                    }
                ],
            },
        },
        "bounds": {
            "sources": MAX_SOURCES,
            "phrases": MAX_PHRASES,
            "competitors": MAX_COMPETITORS,
            "phrase_chars": MAX_PHRASE,
            "excerpt_chars": MAX_EXCERPT,
            "snapshot_bytes": MAX_BYTES,
            "candidates": 25,
            "intent_clusters": MAX_INTENT_CLUSTERS,
        },
        "provenance": {
            "observed": "operator-supplied text and source snapshots",
            "inferred": "analyst intent/relevance hypothesis",
            "metrics": "each non-null metric requires value and source_id; provenance=OPERATOR_ASSERTION; provider_verified=false",
        },
        "optional_snapshot_fields": {
            "intent_clusters": [
                {
                    "id": "cluster-1",
                    "intent": "one buyer problem",
                    "phrase_ids": ["phrase-1"],
                    "evidence": {"demand": [], "competitive_gap": [], "app_proof": []},
                    "test": {"change": "one listing or creative change", "hypothesis": "expected effect and why"},
                }
            ]
        },
        "intent_cluster_guidance": "Supply fresh, distinct evidence for each role. Separate actual search observations from language hypotheses. An empty role stays unknown. Follow the next_action_code and next_action on each opportunity. REVIEW_TEST is advisory and does not grant approval.",
        "no_network": True,
    }
