"""Build a WMM growth.save MARKET_RESEARCH packet from App Store search results.

Agent-side only. WMM core never fetches; this module builds the packet and the
caller (an agent) fetches and saves it with the existing growth.save operation.
The builder itself does no network access: results are passed in.

Honest labelling: `rank` is the position of the app in the iTunes Search API
result list for the term and storefront (at most 60 results). It is not the
in-app App Store organic rank, search volume or difficulty. Those stay null.
"""

import datetime
import hashlib
import json
import re
import urllib.parse
from collections.abc import Callable

ITUNES = "https://itunes.apple.com"
SERP_DEPTH = 60
MAX_PHRASES = 18  # 20 source limit minus own listing, with headroom
MAX_COMPETITORS = 10
LABEL = (
    "Position in the iTunes Search API result list for this term and storefront "
    "(max %d results). Not in-app organic rank, volume or difficulty." % SERP_DEPTH
)


def serp_url(term: str, storefront: str = "us", depth: int = SERP_DEPTH) -> str:
    q = urllib.parse.urlencode({"term": term, "country": storefront, "entity": "software", "limit": depth})
    return f"{ITUNES}/search?{q}"


def lookup_url(app_id: str, storefront: str = "us") -> str:
    return f"{ITUNES}/lookup?{urllib.parse.urlencode({'id': app_id, 'country': storefront})}"


def collect(phrases: list, app_id: str, storefront: str = "us", fetch: Callable[[str], dict] | None = None) -> dict:
    """Fetch SERP lists. `fetch(url) -> dict` must be supplied: these builders never fetch on their own."""
    if fetch is None:
        raise ValueError("Pass a fetch(url) callable; these builders do no network access")
    out = {"serp": {}, "listing": None}
    for term in phrases:
        d = fetch(serp_url(term, storefront))
        out["serp"][term] = [
            {"app_id": str(a["trackId"]), "name": a.get("trackName", ""), "seller": a.get("sellerName", "")}
            for a in d.get("results", [])
        ]
    d = fetch(lookup_url(app_id, storefront))
    rows = d.get("results", [])
    if rows:
        r = rows[0]
        out["listing"] = {
            "name": r.get("trackName", ""),
            "subtitle": r.get("subtitle", ""),
            "description": r.get("description", ""),
        }
    return out


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.casefold()).strip("-")[:40] or "x"


def _source(sid, url, excerpt, retrieved_at, coverage):
    excerpt = excerpt[:1000]
    return {
        "id": sid,
        "url": url,
        "sha256": hashlib.sha256(excerpt.encode()).hexdigest(),
        "retrieved_at": retrieved_at,
        "coverage": coverage,
        "excerpt": excerpt,
    }


def build_packet(config: dict, collected: dict, observed_at: str | None = None, request_id: str | None = None) -> dict:
    """config: app_id, locale, territory, release, platform(optional, default iOS)."""
    observed = observed_at or datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()
    app_id = str(config["app_id"])
    store = config["territory"].lower()
    serp = collected["serp"]
    if not serp or len(serp) > MAX_PHRASES:
        raise ValueError("Provide 1 to %d phrases" % MAX_PHRASES)
    listing = collected.get("listing")
    if not listing:
        raise ValueError("Own listing lookup returned nothing; cannot cite an own listing source")
    own_text = " | ".join(x for x in (listing["name"], listing["subtitle"], listing["description"]) if x)
    sources = [_source("own-listing", lookup_url(app_id, store), own_text, observed, "COMPLETE")]
    phrases, competitors, seen = [], [], set()
    for i, (term, results) in enumerate(serp.items(), 1):
        pos = next((n for n, a in enumerate(results, 1) if a["app_id"] == app_id), None)
        top = "; ".join(f"{n}. {a['name']} ({a['app_id']})" for n, a in enumerate(results[:15], 1))
        own = f"own position {pos} of {len(results)}" if pos else f"own app not in {len(results)} results"
        excerpt = f"{LABEL} term={term!r} storefront={store}. {own}. Top: {top}"
        coverage = "NO_RESULTS" if not results else ("COMPLETE" if pos else "PARTIAL")
        sid = f"serp-{i}-{_slug(term)}"
        sources.append(_source(sid, serp_url(term, store), excerpt, observed, coverage))
        phrases.append(
            {
                "id": f"phrase-{i}-{_slug(term)}",
                "phrase": term,
                "source_ids": [sid],
                "observed": {
                    "demand_signal": None,
                    "competitor_position": (f"Top result: {results[0]['name']}" if results else None),
                },
                "inferred": {"intent": None, "relevance": None},
                "metrics": {
                    "search_volume": None,
                    "difficulty": None,
                    "rank": ({"value": pos, "source_id": sid} if pos else None),
                },
            }
        )
        for a in results[:3]:
            if a["app_id"] != app_id and a["app_id"] not in seen and len(competitors) < MAX_COMPETITORS:
                seen.add(a["app_id"])
                competitors.append(
                    {
                        "id": f"app-{a['app_id']}",
                        "name": a["name"] or a["app_id"],
                        "listing_excerpt": f"{a['name']} by {a['seller']} (top-3 for {term!r})"[:1000],
                        "source_id": sid,
                    }
                )
    day = observed[:10].replace("-", "")
    rid = request_id or f"serp-{app_id}-{store}-{day}"
    return {
        "id": rid,
        "manifest_version": 1,
        "kind": "MARKET_RESEARCH",
        "data": {
            "release": config["release"],
            "snapshot": {
                "platform": config.get("platform", "iOS"),
                "locale": config["locale"],
                "territory": config["territory"],
                "observed_at": observed,
                "own_listing": {"excerpt": own_text[:1000], "source_id": "own-listing"},
                "sources": sources,
                "phrases": phrases,
                "competitors": competitors,
            },
        },
    }


def envelope(app_id: str, packet: dict) -> dict:
    """Input for: python -m mission_control.agent_cli call --origin ... --use-grant"""
    return {"app_id": app_id, "operation": "growth.save", "input": packet}


def validate_in_wmm(packet: dict, context: dict) -> dict:
    """Run WMM's own validator when executed inside the WMM repo."""
    from mission_control.market_research import validate_snapshot

    as_of = packet["data"]["snapshot"]["observed_at"]
    return validate_snapshot(packet["data"]["snapshot"], context, as_of)


if __name__ == "__main__":
    import sys

    with open(sys.argv[1]) as fh:
        cfg = json.load(fh)
    got = collect(cfg["phrases"], cfg["app_id"], cfg["territory"].lower())
    print(json.dumps(envelope(cfg.get("wmm_app_id", ""), build_packet(cfg, got)), ensure_ascii=False))
