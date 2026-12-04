"""Transparent revenue/download estimator: a rank-based heuristic with
UNCALIBRATED constants (no benchmark data or fit is stored in this repo). Every output is
labelled modeled and uncalibrated; do not quote the figures as facts or in marketing copy."""

import json

# Downloads/day at grossing rank r ≈ K * r**(-alpha); conservative defaults.
DOWNLOAD_K, DOWNLOAD_ALPHA = 7500.0, 1.25


def est_daily_downloads(rank, storefront_pop=1.0):
    if rank is None or rank < 1:
        rank = 1
    return DOWNLOAD_K * (rank**-DOWNLOAD_ALPHA) * storefront_pop


POP = {"us": 1.0, "gb": 0.25, "de": 0.3, "jp": 0.6, "cn": 0.9, "kr": 0.25}


def revenue_estimate(chart_rows, price_tier_usd=9.99, rev_share=0.70, storefront="us", days=30):
    """chart_rows: [{'rank':..}] from top-grossing snapshots. Grossing rank
    already encodes spend intensity; we blend share-of-chart heuristics."""
    pop = POP.get(storefront, 0.2)
    rows = []
    for r in chart_rows:
        dl = est_daily_downloads(r["rank"], pop)
        rev = dl * price_tier_usd * rev_share
        rows.append(
            {
                "app_id": r.get("app_id"),
                "rank": r["rank"],
                "downloads_mo": round(dl * days),
                "revenue_mo": round(rev * days, 2),
            }
        )
    return {
        "model": f"downloads={DOWNLOAD_K}*rank^-{DOWNLOAD_ALPHA}; net=downloads*${price_tier_usd}*{rev_share}",
        "storefront": storefront,
        "estimate_modeled": True,
        "calibrated": False,
        "warning": "Uncalibrated rank power law with one flat price tier; not an actual revenue figure.",
        "rows": rows,
    }


if __name__ == "__main__":
    import sys

    rows = [{"app_id": a, "rank": int(b)} for a, b in (x.split("=") for x in sys.argv[1:])]
    print(json.dumps(revenue_estimate(rows), indent=1))
