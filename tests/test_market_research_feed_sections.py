"""Feed sections ride MARKET_RESEARCH snapshots through the immutable store."""

import copy
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from mission_control.common import Invalid
from mission_control.growth_review_store import GrowthReviews
from mission_control.store import Store
from tests.test_market_research import STAMP, fixture


def with_sections(body: dict) -> dict:
    body = copy.deepcopy(body)
    snapshot = body["data"]["snapshot"]
    snapshot["charts"] = {
        "category": "6015",
        "feed": "top-grossing",
        "storefront": "us",
        "snapshots": [{"ts": STAMP, "rows": [{"rank": 1, "app_id": "42", "name": "Rival", "price": 0.0}]}],
        "movers": {
            "window_days": 30,
            "from": "2026-10-01T00:00:00",
            "to": STAMP,
            "movers": [{"app_id": "42", "name": "Rival", "rank_then": 5, "rank_now": 1, "delta": 4}],
            "entrants": [],
            "exits": [],
        },
        "source_ids": ["src-1"],
    }
    snapshot["pricing"] = {
        "ladders": [
            {
                "app_id": "42",
                "n_skus": 3,
                "median": 4.99,
                "quartiles": [2.99, 4.99, 9.99],
                "spread": 7.0,
                "entry_price": 2.99,
                "top_price": 9.99,
                "strategy_label_heuristic": "classic-tier",
            }
        ],
        "elasticity": {
            "pearson_rank_vs_logratings": -0.4,
            "beta": -11.2,
            "n": 10,
            "note": "correlation over 10 apps in one chart snapshot; not causal",
        },
        "label": "Modeled, uncalibrated estimates; never measured revenue.",
        "source_ids": ["src-1"],
    }
    snapshot["niche_grid"] = {
        "storefront": "us",
        "feed": "top-grossing",
        "rows": [
            {
                "category": "6015",
                "name": "Lifestyle",
                "status": "ready",
                "concentration_index": 1200,
                "churn_pct": 8.5,
                "entrants": 3,
                "exits": 1,
                "softness": 68.5,
                "label_heuristic": "look-first",
            },
            {
                "category": "6016",
                "name": "Utilities",
                "status": "warming",
                "concentration_index": None,
                "churn_pct": None,
                "entrants": None,
                "exits": None,
                "softness": None,
                "label_heuristic": None,
            },
        ],
        "source_ids": ["src-1"],
    }
    snapshot["alpha_feed"] = {
        "source": "SpyTok public posts",
        "collected_at": STAMP,
        "items": [
            {
                "date": "2026-10-22",
                "views": 900000,
                "likes": 40000,
                "shares": 9000,
                "saves": 3000,
                "comments": 800,
                "outlier": 55.2,
                "hook_text": "POV your planner talks back",
                "sound": "original audio",
                "link": "https://www.spytok.com/post/1",
            }
        ],
        "source_ids": ["src-1"],
    }
    snapshot["arbitrage"] = {
        "keyword_app": "123",
        "storefront": "us",
        "strikes": [
            {
                "kw": "habit tracker",
                "target_rank": 3,
                "app_id": "42",
                "name": "Rival",
                "lifetime_ratings": 900,
                "reviews_per_day": 0.4,
                "last_updated": "2026-06-01",
                "stale_days": 114,
                "weakness_flags": 3,
                "you_rank": 5,
                "strike_score": 38.0,
            }
        ],
        "source_ids": ["src-1"],
    }
    snapshot["review_topics"] = {
        "app_id": "123",
        "sample": 120,
        "window": {"from": "2026-09-23", "to": "2026-10-23"},
        "loves": [{"topic": "streak", "mentions": 14, "avg_stars": 4.8}],
        "gripes": [{"topic": "sync", "mentions": 9, "avg_stars": 2.1}],
        "quick_wins": ["sync"],
        "source_ids": ["src-1"],
    }
    snapshot["corpus"] = {
        "source": "UI reference corpus",
        "attribution": "metadata + transform-links only; content © its respective owners",
        "totals": {"apps": 12, "screens": 340, "images": 340},
        "last_run": STAMP,
        "screens": [
            {
                "screen_id": "scr-1",
                "app_name": "Some App",
                "first_seen": "2026-10-01",
                "last_seen": "2026-10-23",
                "source_route": "/explore/mobile",
            }
        ],
        "source_ids": ["src-1"],
    }
    return body


class FeedSectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "market.sqlite", seed=False)
        self.store.save_app(
            "sample-one", dict(name="App", release="build-1", locale="en-US", currency="USD", store_app_id="123")
        )
        self.stamp = datetime.fromisoformat(STAMP)
        self.work = GrowthReviews(self.store, lambda: self.stamp)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_all_sections_survive_save_and_list(self) -> None:
        row = self.work.save("sample-one", with_sections(fixture()))
        snapshot = self.work.list("sample-one")["history"][0]["data"]["snapshot"]
        for key in ("charts", "pricing", "niche_grid", "alpha_feed", "arbitrage", "review_topics", "corpus"):
            self.assertIn(key, snapshot)
        self.assertEqual(snapshot["charts"]["movers"]["movers"][0]["delta"], 4)
        self.assertEqual(snapshot["pricing"]["ladders"][0]["strategy_label_heuristic"], "classic-tier")
        self.assertIn("uncalibrated", snapshot["pricing"]["label"])
        self.assertEqual(snapshot["niche_grid"]["rows"][1]["status"], "warming")
        self.assertEqual(snapshot["alpha_feed"]["items"][0]["outlier"], 55.2)
        self.assertEqual(snapshot["arbitrage"]["strikes"][0]["weakness_flags"], 3)
        self.assertEqual(snapshot["review_topics"]["quick_wins"], ["sync"])
        self.assertEqual(snapshot["corpus"]["totals"]["screens"], 340)
        self.assertEqual(row["kind"], "MARKET_RESEARCH")

    def test_section_readout_hash_stable_and_analysis_intact(self) -> None:
        self.work.save("sample-one", with_sections(fixture()))
        readout = self.work.list("sample-one")["history"][0]["readout"]
        self.assertEqual(readout["analysis"]["state"], "OBSERVED")

    def test_rejects_bad_section(self) -> None:
        body = with_sections(fixture())
        body["data"]["snapshot"]["charts"]["source_ids"] = ["missing-source"]
        with self.assertRaises(Invalid):
            self.work.save("sample-one", body)
        body = with_sections(fixture())
        body["data"]["snapshot"]["pricing"]["elasticity"]["pearson_rank_vs_logratings"] = 2.5
        with self.assertRaises(Invalid):
            self.work.save("sample-one", body)
        body = with_sections(fixture())
        body["data"]["snapshot"]["corpus"]["screens"] = [
            dict(body["data"]["snapshot"]["corpus"]["screens"][0], screen_id="s%d" % i) for i in range(25)
        ]
        with self.assertRaises(Invalid):
            self.work.save("sample-one", body)
        body = with_sections(fixture())
        body["data"]["snapshot"]["alpha_feed"]["items"][0]["link"] = "http://localhost/x"
        with self.assertRaises(Invalid):
            self.work.save("sample-one", body)


if __name__ == "__main__":
    unittest.main()
