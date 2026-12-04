"""niche_grid.py — genre defense heatmap. Fans out signals.market() across
major App Store categories and ranks them by a HEURISTIC contest score (low
rank-weight concentration + high chart churn). The score and its labels are ad-hoc and
unvalidated: use them to order what to look at, not as a verdict. python niche_grid.py"""

import datetime
import json
import pathlib
import sys

import signals

CATEGORIES = {
    "6015": "Finance",
    "6016": "Lifestyle",
    "6012": "Shopping",
    "6013": "Utilities",
    "6008": "Productivity",
    "6017": "Education",
    "6020": "Medical",
    "6023": "Food & Drink",
    "6018": "Travel",
    "6024": "Navigation",
    "6009": "News",
    "6010": "Sports",
    "6011": "Books",
    "6014": "Entertainment",
    "6021": "Magazines",
    "6005": "Business",
    "6006": "Developer Tools",
    "6007": "Graphics",
    "6002": "Weather",
    "6022": "Sticker",
}


def grid(storefront="us", feed="top-grossing", limit=50):
    rows = []
    for cat, name in CATEGORIES.items():
        try:
            m = signals.market(cat, storefront, feed)
            if "error" in m:
                rows.append({"category": cat, "name": name, "status": "warming", "note": m["error"]})
                continue
            # defense score: lower HHI + higher churn = softer target
            defense = round((3000 - min(m["rank_weight_concentration_index"], 3000)) / 30 + m["churn_pct"], 1)
            rows.append(
                {
                    "category": cat,
                    "name": name,
                    "concentration_index": m["rank_weight_concentration_index"],
                    "churn_pct": m["churn_pct"],
                    "entrants": m["entrants"],
                    "exits": m["exits"],
                    "softness": defense,
                    "label_heuristic": "look-first" if defense > 45 else "middle" if defense > 25 else "look-last",
                }
            )
        except Exception as e:  # noqa: BLE001 - boundary parse/store best-effort; a bad payload must not abort the run
            rows.append({"category": cat, "name": name, "error": str(e)[:50]})
    rows.sort(key=lambda r: -r.get("softness", -1))
    out = pathlib.Path(__file__).parent / "reports"
    out.mkdir(exist_ok=True)
    fp = out / f"niche_grid_{datetime.date.today()}_{storefront}.md"
    lines = [
        "# Niche contest grid (heuristic) — " + datetime.date.today().isoformat() + f" ({storefront}/{feed})",
        "",
        "| Category | Concentration index | Churn% | Entrants | Heuristic score | Label (unvalidated) |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        if "error" in r or r.get("status") == "warming":
            lines.append(f"| {r['name']} | - | - | - | warming | need 2+ snapshot days |")
        else:
            lines.append(
                f"| {r['name']} | {r['concentration_index']} | {r['churn_pct']} | {r['entrants']} | {r['softness']} | {r['label_heuristic']} |"
            )
    fp.write_text("\n".join(lines), encoding="utf-8")
    return {"report": str(fp), "ranking": rows}


if __name__ == "__main__":
    sf = sys.argv[1] if len(sys.argv) > 1 else "us"
    print(json.dumps(grid(sf), indent=1)[:2400])
