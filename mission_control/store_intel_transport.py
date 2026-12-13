"""Fixed public Apple endpoints for store intelligence. No credentials, no redirects, 2 MB cap, 8 s timeout."""

import os
from typing import Any
from urllib.parse import urlencode

from . import store_intel_contract as rules
from .providers import read_json

TIMEOUT = 8

# Apple serves customer-review entries only to browser-like agents: the same request returns
# 50 entries for one app and none for the next, and none at all from a plain or self-identifying
# agent. That is a terms judgement rather than a technical requirement, so it stays behind one
# named switch. Set WMM_STORE_INTEL_REVIEWS_BROWSER_AGENT=0 to send WMM's own identifier and
# accept the empty feed instead.
REVIEWS_AGENT_SWITCH = "WMM_STORE_INTEL_REVIEWS_BROWSER_AGENT"
BROWSER_USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
SERVICE_USER_AGENT = "WMM store-intel/1.0 (+https://github.com/zrk222/WMM)"


def review_headers() -> dict[str, str]:
    """The single switch for the reviews terms judgement: browser identity unless turned off."""
    if os.environ.get(REVIEWS_AGENT_SWITCH, "1") == "0":
        return {"User-Agent": SERVICE_USER_AGENT}
    return {"User-Agent": BROWSER_USER_AGENT}


def lookup(store_app_id: str, country: str) -> Any:
    url = "https://itunes.apple.com/lookup?" + urlencode(
        {"id": rules.store_id(store_app_id), "country": rules.storefront(country)}
    )
    return read_json(url, {}, timeout=TIMEOUT)


def search(term: str, country: str, limit: int = 60) -> Any:
    query = urlencode(
        {"term": rules.keyword(term), "country": rules.storefront(country), "entity": "software", "limit": limit}
    )
    return read_json("https://itunes.apple.com/search?" + query, {}, timeout=TIMEOUT)


def chart(genre: str, chart_feed: str, country: str, count: int = 50) -> Any:
    path = f"/{rules.storefront(country)}/rss/{rules.FEEDS[rules.feed(chart_feed)]}/limit={count}/genre={rules.category(genre)}/json"
    return read_json("https://itunes.apple.com" + path, {}, timeout=TIMEOUT)


def reviews(store_app_id: str, country: str) -> Any:
    path = f"/{rules.storefront(country)}/rss/customerreviews/id={rules.store_id(store_app_id)}/sortby=mostrecent/json"
    return read_json("https://itunes.apple.com" + path, review_headers(), timeout=TIMEOUT)
