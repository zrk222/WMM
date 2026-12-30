"""Pure store-intelligence rules over public App Store data: validation, movers, topics, audit, modeled revenue.

Everything here is deterministic and offline. Observations are public listing/chart/review facts. Revenue and
download figures are a MODEL from chart rank, always flagged ``estimate_modeled`` and never an actual, a forecast
or a claim to publish. Review topics count words and do not read sentiment. The audit is a public-metadata
checklist, not Apple policy approval and not a ranking prediction.
"""

import re
from datetime import datetime, timezone
from typing import Any

from .common import Invalid

FEEDS = {
    "top-free": "topfreeapplications",
    "top-paid": "toppaidapplications",
    "top-grossing": "topgrossingapplications",
}
MAX_RANK_ROWS = 200
MODEL_NOTE = "MODELED order-of-magnitude estimate from chart rank. Not an actual and not for marketing claims."
DOWNLOAD_K, DOWNLOAD_ALPHA, NET_SHARE = 7500.0, 1.25, 0.70
POPULATION = {"us": 1.0, "gb": 0.25, "de": 0.3, "jp": 0.6, "cn": 0.9, "kr": 0.25}
STOP = frozenset(
    {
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
    }
)


def store_id(value: object, name: str = "store_app_id") -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,15}", value):
        raise Invalid(f"{name}: use the numeric App Store app ID as text")
    return value


def storefront(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-z]{2}", value):
        raise Invalid("storefront: use a lowercase two-letter country code")
    return value


def category(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}", value):
        raise Invalid("category: use the numeric four-digit App Store genre ID as text")
    return value


def feed(value: object) -> str:
    if not isinstance(value, str) or value not in FEEDS:
        raise Invalid("feed: use top-free, top-paid or top-grossing")
    return value


def keyword(value: object) -> str:
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 100:
        raise Invalid("keyword: 1 to 100 characters")
    return " ".join(value.lower().split())


def window_days(value: object) -> int:
    if type(value) is not int or not 1 <= value <= 365:
        raise Invalid("days: whole number from 1 to 365")
    return value


def chart_rows(payload: Any) -> list[dict[str, Any]]:
    """Reduce an Apple RSS chart response to ranked rows; reject anything shaped differently."""
    entries = payload.get("feed", {}).get("entry") if isinstance(payload, dict) else None
    if not isinstance(entries, list) or not 1 <= len(entries) <= 100:
        raise Invalid("Apple chart response was not a valid ranked list")
    rows = []
    for rank, entry in enumerate(entries, 1):
        try:
            rows.append(
                {
                    "rank": rank,
                    "store_app_id": store_id(str(entry["id"]["attributes"]["im:id"])),
                    "name": str(entry["title"]["label"])[:200],
                }
            )
        except (KeyError, TypeError):
            raise Invalid("Apple chart entry was missing its app ID or name") from None
    return rows


def review_rows(payload: Any, limit: int = 200) -> list[dict[str, Any]]:
    entries = payload.get("feed", {}).get("entry", []) if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        raise Invalid("Apple review response was not a list")
    rows = []
    for entry in entries[:limit]:
        if isinstance(entry, dict) and "im:rating" in entry:
            try:
                stars = int(entry["im:rating"]["label"])
            except (KeyError, TypeError, ValueError):
                continue
            if 1 <= stars <= 5:
                rows.append(
                    {
                        "stars": stars,
                        "title": str(entry.get("title", {}).get("label", ""))[:200],
                        "body": str(entry.get("content", {}).get("label", ""))[:280],
                    }
                )
    return rows


def mine_topics(rows: list[dict[str, Any]], top_n: int = 12) -> dict[str, Any]:
    pos: dict[str, int] = {}
    neg: dict[str, int] = {}
    for row in rows:
        text = (row["title"] + " " + row["body"]).replace("\u2019", "'")
        words = {w.strip(",.!?:;()\"'").lower() for w in text.split() if "'" not in w.strip("'")}
        target = pos if row["stars"] >= 4 else neg
        for word in words:
            if len(word) >= 4 and word not in STOP:
                target[word] = target.get(word, 0) + 1

    def top(counts: dict[str, int]) -> list[dict[str, Any]]:
        ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:top_n]
        return [{"topic": word, "mentions": count} for word, count in ordered]

    loves, gripes = top(pos), top(neg)
    loved = {item["topic"] for item in loves}
    return {
        "method": "word-count",
        "sample": len(rows),
        "loves": loves,
        "gripes": gripes,
        "quick_wins": [item["topic"] for item in gripes if item["topic"] not in loved][:5],
    }


def diff_movers(
    old: dict[str, int], new: dict[str, int], names: dict[str, str], limit: int = 25
) -> list[dict[str, Any]]:
    """Positive delta means the app moved up the chart between the two snapshots."""
    moved = [
        {"store_app_id": key, "name": names.get(key), "rank_then": old[key], "rank_now": rank, "delta": old[key] - rank}
        for key, rank in new.items()
        if key in old and old[key] != rank
    ]
    return sorted(moved, key=lambda item: (-abs(item["delta"]), item["store_app_id"]))[:limit]


def revenue_estimate(rows: object, price_usd: object = 9.99, country: str = "us") -> dict[str, Any]:
    country = storefront(country)
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_RANK_ROWS:
        raise Invalid(f"ranks: 1 to {MAX_RANK_ROWS} rows")
    if isinstance(price_usd, bool) or not isinstance(price_usd, (int, float)) or not 0 < price_usd <= 1000:
        raise Invalid("price: a number above 0 and up to 1000")
    out = []
    for row in rows:
        rank = row.get("rank") if isinstance(row, dict) else None
        if type(rank) is not int or rank < 1:
            raise Invalid("each row needs a whole-number rank of 1 or more")
        daily = DOWNLOAD_K * rank**-DOWNLOAD_ALPHA * POPULATION.get(country, 0.2)
        out.append(
            {
                "rank": rank,
                "downloads_30d": round(daily * 30),
                "net_revenue_30d": round(daily * price_usd * NET_SHARE * 30, 2),
            }
        )
    return {
        "estimate_modeled": True,
        "note": MODEL_NOTE,
        "storefront": country,
        "rows": out,
        "model": f"downloads/day={DOWNLOAD_K}*rank^-{DOWNLOAD_ALPHA}*storefront weight; net={NET_SHARE}*price",
    }


def days_since(iso: object, at: datetime) -> int:
    if not isinstance(iso, str):
        return 9999
    try:
        when = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return 9999
    return (at - (when if when.tzinfo else when.replace(tzinfo=timezone.utc))).days


def aso_audit(meta: dict[str, Any], at: datetime) -> dict[str, Any]:
    title = str(meta.get("trackName") or "")
    subtitle = str(meta.get("subtitle") or "")
    words = len(str(meta.get("description") or "").split())
    rating = meta.get("averageUserRating") or 0
    age = days_since(meta.get("currentVersionReleaseDate"), at)
    checks = {
        "title_len<=30": (len(title) <= 30, len(title)),
        "subtitle_used<=30": (0 < len(subtitle) <= 30, len(subtitle)),
        "description>=150_words": (words >= 150, words),
        "separator_in_title": (bool(re.search(r"[,&:\-]", title[:30])), title[:30]),
        "rating>4.2": (rating > 4.2, rating),
        "update_within_90d": (age <= 90, meta.get("currentVersionReleaseDate")),
    }
    passed = sum(1 for ok, _ in checks.values() if ok)
    return {
        "mode": "heuristic-public-metadata",
        "score": round(100 * passed / len(checks)),
        "checks": {k: {"pass": ok, "observed": seen} for k, (ok, seen) in checks.items()},
        "fixes": [f"Adjust {k}: observed={seen}" for k, (ok, seen) in checks.items() if not ok],
    }
