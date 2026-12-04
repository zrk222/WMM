"""pierce.py — EXPERIMENTAL, OFF BY DEFAULT (see ENABLE_ENV). Deep-scrape layer beyond the APIs. Public web pages only.
  1) App Store WEB page (apps.apple.com): ratings histogram, IAP ladder,
     what's-new, seller portfolio, Similarapps shelf.
  2) Google Play page scout: installs text, rating, updated, ASO metadata.
Everything read-only/unauthenticated. Experimental parsing (markup drifts)."""

import datetime
import html
import json
import pathlib
import re
import sqlite3
import urllib.request

UA = {"User-Agent": "wmm-intel/1.0 (experimental page reader)"}
ENABLE_ENV = "STORE_INTEL_EXPERIMENTAL_SCRAPE"


class ExperimentalDisabled(RuntimeError):
    pass


def _require_enabled():
    """Store-page scraping is OFF unless the owner sets STORE_INTEL_EXPERIMENTAL_SCRAPE=1.
    It parses markup with regexes (fragile) and may breach store terms of use: review them first."""
    import os

    if os.environ.get(ENABLE_ENV) != "1":
        raise ExperimentalDisabled(f"pierce is experimental and off by default; set {ENABLE_ENV}=1 to enable")


DB = pathlib.Path(__file__).parent / "intel.db"


def _get(url):
    _require_enabled()
    req = urllib.request.Request(url, headers=UA)  # noqa: S310 - constant https store/API endpoints fetched read-only with a timeout
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 - constant https store/API endpoints fetched read-only with a timeout
        return r.read().decode("utf-8", "replace")


# ---------------- App Store web page ----------------
def appstore_web(app_id, storefront="us"):
    url = f"https://apps.apple.com/{storefront}/app/id{app_id}"
    page = _get(url)
    out: dict[str, object] = {"app_id": str(app_id), "storefront": storefront, "url": url}

    m = re.search(r'"ratingValue"\s*:\s*([\d.]+)', page)
    if m:
        out["rating"] = float(m.group(1))
    m = re.search(r'"reviewCount"\s*:\s*(\d+)', page)
    if m:
        out["rating_count"] = int(m.group(1))

    # IAP ladder: itemListElement-ish price blocks in the In-App Purchases section
    iaps = re.findall(r'"nameOfInAppPurchase"\s*:\s*"([^"]{1,80})"\s*,\s*"price"\s*:\s*\$?([\d.]+)', page)
    if not iaps:
        sect = re.search(r"In-App Purchases(.{0,6000}?)(?:Ratings|\Z)", page, re.S)
        if sect:
            iaps = [
                (html.unescape(n).strip(), p)
                for n, p in re.findall(r">([^<>]{2,60})</span>\s*<[^>]*>\s*\$?([\d.]+)<", sect.group(1))
            ]
    if iaps:
        prices = [float(p) for _, p in iaps]
        out["iap_ladder"] = [{"name": n, "price": float(p)} for n, p in iaps[:20]]
        out["iap_min"], out["iap_max"] = min(prices), max(prices)
        out["median_iap_price"] = round(__import__("statistics").median(prices), 2)  # true median
    else:
        # tolerant fallback: any price-number tokens near "In-App Purchases" section
        sect = re.search(r"(?:In-App Purchases|In-App Purchase)(.{0,9000}?)(?:Ratings|Reviews|\Z)", page, re.S)
        if sect:
            raw_prices = [float(p) for p in re.findall(r"\$\s*([\d.]+\d)", sect.group(1))][:30]
            if raw_prices:
                out["raw_iap_prices"] = raw_prices
                out["iap_min"], out["iap_max"] = min(raw_prices), max(raw_prices)
                out["median_iap_price"] = round(__import__("statistics").median(raw_prices), 2)
                out["iap_parse_mode"] = "fallback-tolerant"

    wn = re.search(r"What.s New.{0,80}?</h2>(.{0,2500}?)</section>", page, re.S)
    if wn:
        txt = re.sub(r"<[^>]+>", " ", wn.group(1))
        out["whats_new_excerpt"] = html.unescape(re.sub(r"\s+", " ", txt)).strip()[:400]

    similar = re.findall(r'/([a-z]{2})/app/(?:[^/"]+)/id(\d{6,12})', page)
    ids = {i for _, i in similar} - {str(app_id)}
    out["similar_shelf_ids"] = sorted(ids)[:12]
    out["parse_quality"] = "partial-experimental"
    return out


def pierce_and_store(app_id, storefront="us"):
    d = appstore_web(app_id, storefront)
    con = sqlite3.connect(DB)
    ts = datetime.datetime.utcnow().isoformat(timespec="seconds")
    con.execute("""CREATE TABLE IF NOT EXISTS web_pierce(
        ts TEXT, app_id TEXT, storefront TEXT, payload TEXT)""")
    con.execute("INSERT INTO web_pierce VALUES (?,?,?,?)", (ts, str(app_id), storefront, json.dumps(d)[:8000]))
    con.commit()
    con.close()
    d["stored_ts"] = ts
    return d


# ---------------- Google Play scout ----------------
PLAY_HOST = "https://play.google.com"


def play_scout(package, lang="en", country="us"):
    url = f"{PLAY_HOST}/store/apps/details?id={package}&hl={lang}&gl={country}"
    page = _get(url)
    out = {"package": package, "url": url}
    m = re.search(r'itemprop="name">\s*<span[^>]*>([^<]+)</span>', page) or re.search(
        r"<title[^>]*>([^<]+)</title>", page
    )
    if m:
        out["title"] = html.unescape(m.group(1)).strip()[:80]
    m = re.search(r'\[\[\["?([\d.]+)"?\],\[(\d+)\]', page) or re.search(
        r'aria-label="Rated ([\d.]+) stars out of five stars"', page
    )
    if m:
        out["rating"] = float(m.group(1))
    m = re.search(r">\s*([\d.]+[KM]?\+?)\s*<[^>]*>\s*Downloads", page) or re.search(
        r'"([\d,.]+[KM]?\+?)"\s*,\s*"Downloads', page
    )
    if m:
        out["downloads_band"] = m.group(1)
    m = re.search(r"Updated on\s*</div>\s*<div[^>]*>([^<]+)<", page)
    if m:
        out["updated_label"] = m.group(1).strip()
    m = re.search(r"Contains ads", page)
    out["contains_ads"] = bool(m)
    m = re.search(r"In-app purchases[^<]*", page)
    out["iap_flag"] = bool(m)
    out["parse_quality"] = "partial-experimental"
    return out


if __name__ == "__main__":
    import sys

    c = sys.argv[1]
    if c == "ios":
        print(json.dumps(pierce_and_store(sys.argv[2], *(sys.argv[3:4] or ["us"])), indent=1)[:1600])
    elif c == "play":
        print(json.dumps(play_scout(sys.argv[2]), indent=1))
