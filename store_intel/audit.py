"""ASO audit + reviews fetch. Reviews via public iTunes RSS; audit scores
metadata hygiene (title/subtitle/keyword length, rating velocity)."""

import json, re, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta


def reviews(app_id, storefront="us", limit=50):
    url = f"https://itunes.apple.com/{storefront}/rss/customerreviews/id={app_id}/sortby=mostrecent/json"
    req = urllib.request.Request(url, headers={"User-Agent": "wmm-intel/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.loads(r.read().decode())
    out = []
    for e in d["feed"].get("entry", [])[:limit]:
        if isinstance(e, dict) and "im:rating" in e:
            out.append(
                {
                    "stars": int(e["im:rating"]["label"]),
                    "title": e.get("title", {}).get("label", ""),
                    "body": e.get("content", {}).get("label", "")[:280],
                    "when": e.get("updated", {}).get("label", ""),
                }
            )
    return out


def aso_audit(meta):
    """meta: dict from engine.lookup()['raw']-ish fields."""
    title = meta.get("trackName", "") or ""
    subtitle = meta.get("subtitle", "") or ""
    desc = meta.get("description", "") or ""
    kw_first30 = title[:30]
    checks = {
        "title_len<=30": (len(title) <= 30, len(title)),
        "subtitle_used<=30": (0 < len(subtitle) <= 30, len(subtitle)),
        "desc>=150w": (len(desc.split()) >= 150, len(desc.split())),
        "has_keywords_in_title": (bool(re.search(r"[,&\-]", kw_first30)), kw_first30),
        "rating>4.2": ((meta.get("averageUserRating") or 0) > 4.2, meta.get("averageUserRating")),
        "fresh_update_90d": (
            _days_since(meta.get("currentVersionReleaseDate")) <= 90,
            meta.get("currentVersionReleaseDate"),
        ),
        "iap_price_visible": (meta.get("formattedPrice") is not None, meta.get("formattedPrice")),
    }
    score = round(100 * sum(v[0] for v in checks.values()) / len(checks))
    return {
        "score": score,
        "mode": "heuristic-public-metadata",
        "checks": checks,
        "fixes": [f"Adjust {k}: observed={v[1]}" for k, v in checks.items() if not v[0]],
    }


def _days_since(iso):
    if not iso:
        return 9999
    try:
        return (datetime.utcnow() - datetime.fromisoformat(iso.replace("Z", "+00:00").replace("+00:00", ""))).days
    except Exception:
        return 9999
