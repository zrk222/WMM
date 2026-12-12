import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import feed_packets as fp

CFG = {
    "app_id": "111",
    "locale": "en-US",
    "territory": "US",
    "release": "1.0",
    "own_listing_excerpt": "WizeMe | Plan | Desc",
    "wmm_app_id": "wmm-app-1",
}
NOW = "2026-12-03T07:00:00+00:00"
CONTEXT = {"locale": "en-US", "release": "1.0"}


def validate(packet: dict) -> dict:
    return fp.validate_in_wmm(packet, CONTEXT)


class FeedPacketTests(unittest.TestCase):
    def test_charts_packet_validates(self) -> None:
        collected = {
            "chart_url": "https://itunes.apple.com/us/rss/top-grossing/limit=50/genre=6015/json",
            "category": "6015",
            "feed": "top-grossing",
            "storefront": "us",
            "snapshots": [
                {
                    "ts": "2026-12-03T06:00:00",
                    "rows": [
                        {"rank": 1, "app_id": "42", "name": "Rival", "price": 0.0},
                        {"rank": 2, "app_id": "111", "name": "WizeMe", "price": 0.0},
                    ],
                }
            ],
            "movers": {
                "window_days": 30,
                "from": "2026-11-03T06:00:00",
                "to": "2026-12-03T06:00:00",
                "movers": [{"app_id": "42", "name": "Rival", "rank_then": 5, "rank_now": 1, "delta": 4}],
                "entrants": [],
                "exits": [{"app_id": "77", "name": "Old", "rank_then": 9}],
            },
        }
        packet = fp.build_charts_packet(CFG, collected, observed_at=NOW)
        out = validate(packet)
        self.assertEqual(out["charts"]["snapshots"][0]["rows"][1]["app_id"], "111")
        self.assertEqual(out["charts"]["movers"]["movers"][0]["delta"], 4)
        self.assertEqual(packet["data"]["snapshot"]["phrases"], [])
        self.assertTrue(packet["id"].startswith("charts-111-us-"))

    def test_pricing_packet_validates_with_model_label(self) -> None:
        collected = {
            "source_url": "https://example.com/pricing-capture",
            "ladders": [
                {
                    "app_id": "42",
                    "n_skus": 5,
                    "median": 4.99,
                    "quartiles": [2.99, 4.99, 9.99],
                    "spread": 17.0,
                    "entry_price": 0.99,
                    "top_price": 17.99,
                    "strategy_label_heuristic": "classic-tier",
                }
            ],
            "elasticity": {
                "pearson_rank_vs_logratings": -0.42,
                "beta": -12.5,
                "n": 12,
                "note": "correlation over 12 apps in one chart snapshot; not causal",
            },
        }
        packet = fp.build_pricing_packet(CFG, collected, observed_at=NOW)
        out = validate(packet)
        self.assertEqual(out["pricing"]["provenance"], "MODELED_UNCALIBRATED")
        self.assertIn("uncalibrated", out["pricing"]["label"])
        self.assertEqual(out["pricing"]["elasticity"]["n"], 12)

    def test_pricing_requires_data(self) -> None:
        with self.assertRaises(ValueError):
            fp.build_pricing_packet(
                CFG,
                {"source_url": "https://example.com", "ladders": [], "elasticity": {"error": "thin chart"}},
                observed_at=NOW,
            )

    def test_niche_grid_packet_validates_warming_rows(self) -> None:
        collected = {
            "source_url": "https://example.com/niche-scan",
            "storefront": "us",
            "feed": "top-grossing",
            "rows": [
                {
                    "category": "6015",
                    "name": "Lifestyle",
                    "concentration_index": 1200,
                    "churn_pct": 8.5,
                    "entrants": 3,
                    "exits": 1,
                    "softness": 68.5,
                    "label_heuristic": "look-first",
                },
                {"category": "6016", "name": "Utilities", "status": "warming", "note": "need 2+ snapshot days"},
            ],
        }
        packet = fp.build_niche_grid_packet(CFG, collected, observed_at=NOW)
        out = validate(packet)
        rows = out["niche_grid"]["rows"]
        self.assertEqual(rows[0]["status"], "ready")
        self.assertEqual(rows[1]["status"], "warming")
        self.assertIsNone(rows[1]["softness"])
        self.assertEqual(out["niche_grid"]["provenance"], "HEURISTIC_UNVALIDATED")

    def test_alpha_feed_packet_validates(self) -> None:
        collected = {
            "source": "SpyTok public posts",
            "source_url": "https://www.spytok.com/api/frontend/posts",
            "collected_at": NOW,
            "items": [
                {
                    "date": "2026-12-02",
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
        }
        packet = fp.build_alpha_feed_packet(CFG, collected, observed_at=NOW)
        out = validate(packet)
        self.assertEqual(out["alpha_feed"]["items"][0]["outlier"], 55.2)
        self.assertEqual(out["alpha_feed"]["provenance"], "THIRD_PARTY_DISCOVERY_INPUT")

    def test_arbitrage_packet_validates(self) -> None:
        collected = {
            "source_url": "https://itunes.apple.com/search",
            "keyword_app": "111",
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
                    "stale_days": 185,
                    "weakness_flags": 3,
                    "you_rank": 5,
                    "strike_score": 38.0,
                }
            ],
        }
        packet = fp.build_arbitrage_packet(CFG, collected, observed_at=NOW)
        out = validate(packet)
        self.assertEqual(out["arbitrage"]["strikes"][0]["weakness_flags"], 3)
        self.assertEqual(out["arbitrage"]["strikes"][0]["you_rank"], 5)

    def test_review_topics_packet_validates(self) -> None:
        collected = {
            "source_url": "https://itunes.apple.com/us/rss/customerreviews/id=111/json",
            "app_id": "111",
            "window": {"from": "2026-11-01", "to": "2026-12-03"},
            "topics": {
                "app_id": "111",
                "sample": 120,
                "loves": [{"topic": "streak", "mentions": 14, "avg_stars": 4.8}],
                "gripes": [{"topic": "sync", "mentions": 9, "avg_stars": 2.1}],
                "quick_wins": ["sync"],
            },
        }
        packet = fp.build_review_topics_packet(CFG, collected, observed_at=NOW)
        out = validate(packet)
        self.assertEqual(out["review_topics"]["loves"][0]["topic"], "streak")
        self.assertEqual(out["review_topics"]["sample"], 120)

    def test_corpus_packet_validates(self) -> None:
        collected = {
            "source_url": "https://example.com/explore/mobile",
            "stats": {"apps_total": 12, "screens_total": 340, "images_total": 340},
            "last_run": "2026-12-03T05:00:00",
            "screens": [
                {
                    "screen_id": "scr-1",
                    "app_name": "Some App",
                    "first_seen": "2026-12-01",
                    "last_seen": "2026-12-03",
                    "source_route": "/explore/mobile",
                }
            ],
        }
        packet = fp.build_corpus_packet(CFG, collected, observed_at=NOW)
        out = validate(packet)
        self.assertEqual(out["corpus"]["source"], "UI reference corpus")
        self.assertEqual(out["corpus"]["totals"]["screens"], 340)
        self.assertEqual(out["corpus"]["provenance"], "THIRD_PARTY_REFERENCE")

    def test_validator_rejects_bad_section_content(self) -> None:
        collected = {
            "chart_url": "https://itunes.apple.com/us/rss/top-grossing/limit=50/genre=6015/json",
            "category": "6015",
            "feed": "top-grossing",
            "storefront": "us",
            "snapshots": [{"ts": NOW, "rows": [{"rank": 1, "app_id": "42", "name": "Rival", "price": 0.0}]}],
            "movers": None,
        }
        packet = fp.build_charts_packet(CFG, collected, observed_at=NOW)
        from mission_control.common import Invalid

        bad = dict(packet)
        bad["data"] = {
            "release": "1.0",
            "snapshot": dict(
                packet["data"]["snapshot"],
                charts=dict(packet["data"]["snapshot"]["charts"], source_ids=["not-a-source"]),
            ),
        }
        with self.assertRaises(Invalid):
            validate(bad)
        bad2 = dict(packet)
        section = dict(packet["data"]["snapshot"]["charts"])
        section["snapshots"] = [dict(section["snapshots"][0], rows=[dict(section["snapshots"][0]["rows"][0], rank=-3)])]
        bad2["data"] = {"release": "1.0", "snapshot": dict(packet["data"]["snapshot"], charts=section)}
        with self.assertRaises(Invalid):
            validate(bad2)

    def test_envelope_shape(self) -> None:
        collected = {
            "chart_url": "https://itunes.apple.com/us/rss/top-grossing/limit=50/genre=6015/json",
            "category": "6015",
            "feed": "top-grossing",
            "storefront": "us",
            "snapshots": [{"ts": NOW, "rows": [{"rank": 1, "app_id": "42", "name": "Rival", "price": 0.0}]}],
            "movers": None,
        }
        packet = fp.build_charts_packet(CFG, collected, observed_at=NOW)
        env = fp.pack_envelope(CFG, packet)
        self.assertEqual(env["operation"], "growth.save")
        self.assertEqual(env["app_id"], "wmm-app-1")
        self.assertIs(env["input"], packet)


if __name__ == "__main__":
    unittest.main()
