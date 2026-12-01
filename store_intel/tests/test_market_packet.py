import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import experiment_draft as ed
import market_packet as mp

APP = "111"


def fake_fetch(url: str) -> dict:
    if "/lookup" in url:
        return {"results": [{"trackId": 111, "trackName": "WizeMe", "subtitle": "Plan", "description": "Desc"}]}
    if "alpha" in url:
        return {
            "results": [
                {"trackId": 5, "trackName": "Other", "sellerName": "S"},
                {"trackId": 111, "trackName": "WizeMe", "sellerName": "Me"},
            ]
        }
    if "beta" in url:
        return {"results": [{"trackId": 6, "trackName": "Else", "sellerName": "T"}]}
    return {"results": []}


CFG = {"app_id": APP, "locale": "en-US", "territory": "US", "release": "1.0"}
NOW = "2026-11-30T06:00:00+00:00"


class PacketTests(unittest.TestCase):
    def packet(self, phrases: tuple | list = ("alpha", "beta", "gamma")) -> dict:
        return mp.build_packet(CFG, mp.collect(list(phrases), APP, "us", fake_fetch), NOW)

    def test_rank_and_coverage(self) -> None:
        p = self.packet()["data"]["snapshot"]
        by = {x["phrase"]: x for x in p["phrases"]}
        self.assertEqual(by["alpha"]["metrics"]["rank"]["value"], 2)
        self.assertIsNone(by["beta"]["metrics"]["rank"])
        self.assertIsNone(by["alpha"]["metrics"]["search_volume"])
        cov = {s["id"].split("-")[1]: s["coverage"] for s in p["sources"] if s["id"].startswith("serp")}
        self.assertEqual(sorted(cov.values()), ["COMPLETE", "NO_RESULTS", "PARTIAL"])

    def test_hashes_and_label(self) -> None:
        import hashlib

        for s in self.packet()["data"]["snapshot"]["sources"]:
            self.assertEqual(hashlib.sha256(s["excerpt"].encode()).hexdigest(), s["sha256"])
        self.assertIn("Not in-app organic rank", self.packet()["data"]["snapshot"]["sources"][1]["excerpt"])

    def test_deterministic_and_dated_id(self) -> None:
        a, b = self.packet(), self.packet()
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
        self.assertEqual(a["id"], "serp-111-us-20261130")
        self.assertEqual(a["kind"], "MARKET_RESEARCH")

    def test_limits_and_missing_listing(self) -> None:
        with self.assertRaises(ValueError):
            self.packet(["p%d" % i for i in range(19)])
        c = mp.collect(["alpha"], APP, "us", lambda u: {"results": []})
        with self.assertRaises(ValueError):
            mp.build_packet(CFG, c, NOW)

    def test_validates_with_wmm_when_available(self) -> None:
        try:
            sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
            from mission_control.market_research import validate_snapshot  # noqa: F401
        except ImportError:
            self.skipTest("mission_control not importable")
        out = mp.validate_in_wmm(self.packet(), {"locale": "en-US"})
        self.assertEqual(out["phrases"][0]["metrics"]["rank"]["provider_verified"], False)

    def test_no_network_in_builder(self) -> None:
        import inspect

        self.assertNotIn("urlopen", inspect.getsource(mp.build_packet))


class DraftTests(unittest.TestCase):
    def test_rank_not_primary_metric(self) -> None:
        with self.assertRaises(ValueError):
            ed.draft("n", "h", "rank", "s", "r")

    def test_draft_not_ready_and_blanks_explicit(self) -> None:
        d = ed.draft("n", "h", "paid_conversion", "stop at N", "revert listing", ["alpha"])
        self.assertFalse(d["ready"])
        self.assertIn("baseline_rate", d["missing"])
        self.assertEqual(d["input"]["control"], ed.REQUIRED)


if __name__ == "__main__":
    unittest.main()
