"""Fixed public Apple endpoints for store intelligence. No credentials, no redirects, 2 MB cap, 8 s timeout."""

from typing import Any
from urllib.parse import urlencode

from . import store_intel_contract as rules
from .providers import read_json

TIMEOUT = 8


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
    return read_json("https://itunes.apple.com" + path, {}, timeout=TIMEOUT)
