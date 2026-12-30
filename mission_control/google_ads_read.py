"""Read-only Google Ads search-term reads: one fixed query, no mutation path.

The credential is an OAuth client and refresh token for the ``adwords`` scope.
Google sunset developer tokens on 9 September 2026: access levels now belong to
the Google Cloud project that owns the OAuth client, and a token sent in a header
is optional and ignored. Google publishes no read-only scope for this API, so
read-only is a property of this module: it issues one token exchange and two
reporting queries, and it contains no mutate call to reach.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import date, datetime, time, timedelta
from typing import cast
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, build_opener
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .common import Invalid, now, required
from .payment_signature import bounded_tree, unique_pairs
from .providers import NoRedirect

API_VERSION = "v26"
HOST = "https://googleads.googleapis.com"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 -- a documented endpoint, not a secret
SCOPE = "https://www.googleapis.com/auth/adwords"
MAX_RESPONSE = 8388608
MAX_DAYS = 90
MAX_ROWS = 10000
CUSTOMER = re.compile(r"^[0-9]{10}$")
DAY = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
CREDENTIAL_FIELDS = ("client_id", "client_secret", "refresh_token", "customer_id")
COLUMNS = (
    "term",
    "campaign",
    "ad_group",
    "window_start",
    "window_end",
    "impressions",
    "clicks",
    "spend_minor",
    "conversions",
)
ACCOUNT_QUERY = "SELECT customer.currency_code, customer.time_zone FROM customer"
TERMS_QUERY = (
    "SELECT search_term_view.search_term, campaign.name, ad_group.name, metrics.impressions, "
    "metrics.clicks, metrics.cost_micros, metrics.conversions FROM search_term_view "
    "WHERE segments.date BETWEEN '{start}' AND '{end}'"
)
BOUNDARIES = (
    "Reported spend is what the provider charged for these searches; it is not a forecast.",
    "Conversions are the provider's own count and do not prove paid customers.",
    "A fraction of a conversion still protects its term, so fractional counts round up.",
    "Access level belongs to the Google Cloud project that owns the OAuth client; a test project reads test accounts only.",
)


class AdsReadError(Invalid):
    """Closed error classification; never a raw provider or network disclosure."""

    def __init__(self, code: str, message: str) -> None:
        """Carry only a closed operational code to callers."""
        self.code = code
        super().__init__(message)


def credential(value: object) -> dict:
    """Accept exactly the four fields a read needs, and nothing that could sign in."""
    if not isinstance(value, dict) or set(value) != set(CREDENTIAL_FIELDS):
        raise Invalid("Use the exact Google Ads credential fields")
    saved = {name: required(value[name], name.replace("_", " ").title(), 400) for name in CREDENTIAL_FIELDS}
    customer_id = saved["customer_id"].replace("-", "").replace(" ", "")
    if not CUSTOMER.match(customer_id):
        raise Invalid("Use the ten-digit Google Ads customer ID")
    saved["customer_id"] = customer_id
    return saved


def window(value: object) -> tuple[date, date]:
    """Read one bounded reporting window as plain dates."""
    if not isinstance(value, dict) or set(value) != {"start", "end"}:
        raise Invalid("Use the exact reporting window fields")
    try:
        start = date.fromisoformat(required(value["start"], "Window start", 10))
        end = date.fromisoformat(required(value["end"], "Window end", 10))
    except ValueError as exc:
        raise Invalid("Use reporting dates as YYYY-MM-DD") from exc
    if end <= start:
        raise Invalid("The window must end after it starts")
    if (end - start).days > MAX_DAYS:
        raise Invalid(f"Use a window of at most {MAX_DAYS} days; split longer ranges")
    return start, end


def _post(url: str, headers: dict[str, str], body: dict) -> dict:
    """One bounded fixed-destination HTTPS read; never follows a redirect."""
    request = Request(  # noqa: S310 -- callers pass the two documented HTTPS endpoints below.
        url,
        data=json.dumps(body, allow_nan=False).encode(),
        headers={"Accept": "application/json", "Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=20) as response:
            raw = response.read(MAX_RESPONSE + 1)
    except HTTPError as exc:
        code = (
            "PERMISSION_REQUIRED" if exc.code in (401, 403) else "RATE_LIMITED" if exc.code == 429 else "PROVIDER_ERROR"
        )
        raise AdsReadError(code, "Google Ads read failed with HTTP " + str(exc.code)) from None
    except (URLError, TimeoutError, OSError):
        raise AdsReadError("NETWORK_ERROR", "Google Ads read failed; the saved credential is unchanged") from None
    if len(raw) > MAX_RESPONSE:
        raise AdsReadError("RESPONSE_TOO_LARGE", "Google Ads returned more than 8 MB; narrow the window")
    try:
        payload = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_pairs)
        bounded_tree(payload)
    except (ValueError, UnicodeError, RecursionError, Invalid):
        raise AdsReadError("INVALID_RESPONSE", "Google Ads returned invalid or ambiguous JSON") from None
    return cast(dict, payload)


def access_token(saved: dict) -> str:
    """Exchange the stored refresh token for one short-lived access token."""
    payload = _post(
        TOKEN_URL,
        {},
        {
            "grant_type": "refresh_token",
            "client_id": saved["client_id"],
            "client_secret": saved["client_secret"],
            "refresh_token": saved["refresh_token"],
        },
    )
    token = payload.get("access_token")
    if not isinstance(token, str) or not token:
        raise AdsReadError("PERMISSION_REQUIRED", "The refresh token did not return an access token; grant it again")
    return token


def _call(saved: dict, token: str, query: str) -> list[dict]:
    """Send one GAQL reporting query to the customer's own account."""
    url = f"{HOST}/{API_VERSION}/customers/{quote(saved['customer_id'])}/googleAds:search"
    payload = _post(url, {"Authorization": "Bearer " + token}, {"query": query})
    if payload.get("nextPageToken"):
        raise AdsReadError("RESULT_TOO_LARGE", "The window returned more rows than one read; narrow it")
    rows = payload.get("results", [])
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise AdsReadError("INVALID_RESPONSE", "Google Ads returned unreadable reporting rows")
    return rows


def _mapping(value: object) -> dict:
    """Treat anything that is not a JSON object as an absent one."""
    return cast(dict, value) if isinstance(value, dict) else {}


def _text(value: object, name: str) -> str:
    """Provider text is data, so a missing name is a closed provider error."""
    try:
        return required(value, name, 400)
    except Invalid:
        raise AdsReadError("INVALID_RESPONSE", f"Google Ads returned a row without a {name.lower()}") from None


def _count(value: object, name: str) -> int:
    """Provider counts arrive as decimal strings; anything else is refused."""
    try:
        number = int(str(value))
    except (TypeError, ValueError):
        raise AdsReadError("INVALID_RESPONSE", f"Google Ads returned an unreadable {name}") from None
    if number < 0:
        raise AdsReadError("INVALID_RESPONSE", f"Google Ads returned a negative {name}")
    return number


def _spend(micros: object) -> int:
    """Convert cost in micros to minor currency units, refusing a fractional unit."""
    return _count(micros, "cost") // 10000


def _conversions(value: object) -> int:
    """Round a fractional conversion up so a term that converted is never flagged."""
    try:
        number = float(str(value))
    except (TypeError, ValueError):
        raise AdsReadError("INVALID_RESPONSE", "Google Ads returned an unreadable conversion count") from None
    if number < 0 or number != number:
        raise AdsReadError("INVALID_RESPONSE", "Google Ads returned an unusable conversion count")
    return int(-(-number // 1))


def _boundaries(zone: str, start: date, end: date) -> tuple[str, str]:
    """Place the window in the account's own time zone, as the export needs it."""
    try:
        local = ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError):
        raise AdsReadError("INVALID_RESPONSE", "Google Ads returned an unknown account time zone") from None
    first = datetime.combine(start, time(), tzinfo=local)
    last = datetime.combine(end + timedelta(days=1), time(), tzinfo=local)
    return first.isoformat(), last.isoformat()


def _export(rows: list[dict]) -> str:
    """Write the rows in the exact column shape the inventory upload already reads."""
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({name: row[name] for name in COLUMNS})
    return buffer.getvalue()


def account(saved: dict, token: str) -> dict:
    """Read the currency and time zone the account reports in."""
    rows = _call(saved, token, ACCOUNT_QUERY)
    customer = _mapping(rows[0].get("customer")) if rows else {}
    currency = customer.get("currencyCode")
    zone = customer.get("timeZone")
    if not isinstance(currency, str) or not isinstance(zone, str):
        raise AdsReadError("INVALID_RESPONSE", "Google Ads did not return the account currency and time zone")
    return {"customer_id": saved["customer_id"], "currency": currency, "time_zone": zone}


def search_terms(value: object, *, reporting: object) -> dict:
    """Read the paid search terms behind one window; nothing is written or changed."""
    saved = credential(value)
    start, end = window(reporting)
    token = access_token(saved)
    profile = account(saved, token)
    first, last = _boundaries(profile["time_zone"], start, end)
    query = TERMS_QUERY.format(start=start.isoformat(), end=end.isoformat())
    rows = []
    for item in _call(saved, token, query)[:MAX_ROWS]:
        view = _mapping(item.get("searchTermView"))
        campaign = _mapping(item.get("campaign"))
        ad_group = _mapping(item.get("adGroup"))
        metrics = _mapping(item.get("metrics"))
        rows.append(
            {
                "term": _text(view.get("searchTerm"), "Term"),
                "campaign": _text(campaign.get("name"), "Campaign"),
                "ad_group": _text(ad_group.get("name"), "Ad group"),
                "window_start": first,
                "window_end": last,
                "impressions": _count(metrics.get("impressions", 0), "impression count"),
                "clicks": _count(metrics.get("clicks", 0), "click count"),
                "spend_minor": _spend(metrics.get("costMicros", 0)),
                "conversions": _conversions(metrics.get("conversions", 0)),
            }
        )
    if not rows:
        raise AdsReadError("NO_ROWS", "Google Ads returned no search terms for this window")
    text = _export(rows)
    return {
        "account": profile,
        "range": {"start": start.isoformat(), "end": end.isoformat()},
        "query": query,
        "rows": rows,
        "export_text": text,
        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "read_at": now(),
        "scope": SCOPE,
        "boundaries": list(BOUNDARIES),
    }
