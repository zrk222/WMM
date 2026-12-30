"""Store intelligence: pure rules, app-scoped SQLite history, bounded public reads and the modeled-revenue label."""

import json
import tempfile
import unittest
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest.mock import patch

from mission_control import migrations
from mission_control import store_intel_contract as rules
from mission_control import store_intel_store as module
from mission_control import store_intel_transport as transport
from mission_control.common import Invalid
from mission_control.db import connection
from mission_control.store import Store
from mission_control.store_intel_store import StoreIntel

START = datetime(2026, 12, 3, 2, 0, tzinfo=timezone.utc)


def chart(ids: Iterable) -> dict:
    return {"feed": {"entry": [{"id": {"attributes": {"im:id": str(i)}}, "title": {"label": f"App {i}"}} for i in ids]}}


def reviews() -> dict:
    def entry(stars: int, title: str, body: str) -> dict:
        return {"im:rating": {"label": str(stars)}, "title": {"label": title}, "content": {"label": body}}

    return {
        "feed": {
            "entry": [
                {"author": {}},
                entry(5, "Great", "calming gentle design"),
                entry(1, "Crashes", "crashes constantly login broken"),
                entry(2, "Login", "login broken again"),
                entry(9, "Bad", "stars out of range"),
            ]
        }
    }


def listing(**changes: object) -> dict:
    row = {
        "trackId": 111,
        "trackName": "Habit - Tracker",
        "subtitle": "Small steps",
        "averageUserRating": 4.6,
        "currentVersionReleaseDate": "2026-11-20T00:00:00Z",
        "description": "word " * 160,
    }
    row.update(changes)
    return {"resultCount": 1, "results": [row]}


class Source:
    """Recorded-shape replacement for the transport module."""

    def __init__(self) -> None:
        self.charts = []
        self.search_results = {"results": []}
        self.review_payload = reviews()
        self.lookup_payload = listing()

    def chart(self, genre: str, feed: str, country: str) -> dict:
        return self.charts.pop(0) if len(self.charts) > 1 else self.charts[0]

    def search(self, term: str, country: str) -> dict:
        return self.search_results

    def reviews(self, store_app_id: int, country: str) -> dict:
        return self.review_payload

    def lookup(self, store_app_id: int, country: str) -> dict:
        return self.lookup_payload


class RulesTests(unittest.TestCase):
    def test_identifier_rules_reject_injection_and_wrong_shape(self) -> None:
        for bad in ("12a", "", "1" * 16, 123, None, "1;2"):
            with self.assertRaises(Invalid):
                rules.store_id(bad)
        for bad in ("USA", "us ", 5):
            with self.assertRaises(Invalid):
                rules.storefront(bad)
        for bad in ("601", "abcd", 6013):
            with self.assertRaises(Invalid):
                rules.category(bad)
        with self.assertRaises(Invalid):
            rules.feed("all")
        with self.assertRaises(Invalid):
            rules.window_days(0)
        with self.assertRaises(Invalid):
            rules.window_days(True)
        self.assertEqual(rules.keyword("  Habit   Tracker "), "habit tracker")

    def test_chart_rows_bounds_and_shape(self) -> None:
        self.assertEqual([r["rank"] for r in rules.chart_rows(chart([5, 6]))], [1, 2])
        for bad in ({}, {"feed": {"entry": []}}, chart(range(1, 102)), {"feed": {"entry": [{"id": {}}]}}):
            with self.assertRaises(Invalid):
                rules.chart_rows(bad)

    def test_topics_ignore_bad_ratings_and_contractions(self) -> None:
        rows = rules.review_rows(reviews())
        self.assertEqual(len(rows), 3)
        topics = rules.mine_topics(rows + [{"stars": 1, "title": "It\u2019s bad", "body": "don\u2019t buy"}])
        self.assertEqual({g["topic"] for g in topics["gripes"][:2]}, {"broken", "login"})
        self.assertIn("login", topics["quick_wins"])
        self.assertFalse(any("'" in g["topic"] or "\u2019" in g["topic"] for g in topics["gripes"]))
        self.assertEqual(topics["method"], "word-count")

    def test_movers_direction_and_ordering(self) -> None:
        moved = rules.diff_movers({"a": 5, "b": 1, "z": 3}, {"a": 2, "b": 3, "c": 9, "z": 3}, {"a": "A"})
        self.assertEqual([(m["store_app_id"], m["delta"]) for m in moved], [("a", 3), ("b", -2)])

    def test_revenue_is_always_a_labeled_model(self) -> None:
        result = rules.revenue_estimate([{"rank": 1}, {"rank": 10}], 4.99, "us")
        self.assertIs(result["estimate_modeled"], True)
        self.assertIn("not for marketing claims", result["note"])
        self.assertGreater(result["rows"][0]["net_revenue_30d"], result["rows"][1]["net_revenue_30d"])
        for bad in ([], "x", [{"rank": 0}], [{"rank": "1"}], [{}] * 201):
            with self.assertRaises(Invalid):
                rules.revenue_estimate(bad)
        for price in (0, -1, 1001, True, "9"):
            with self.assertRaises(Invalid):
                rules.revenue_estimate([{"rank": 1}], price)

    def test_audit_scores_and_flags_stale_listing(self) -> None:
        good = rules.aso_audit(listing()["results"][0], START)
        self.assertEqual(good["score"], 100)
        stale = rules.aso_audit(
            listing(currentVersionReleaseDate="2025-01-01T00:00:00Z", subtitle="")["results"][0], START
        )
        self.assertLess(stale["score"], 100)
        self.assertFalse(stale["checks"]["update_within_90d"]["pass"])
        self.assertEqual(rules.days_since("garbage", START), 9999)
        self.assertEqual(rules.days_since(None, START), 9999)


class TransportTests(unittest.TestCase):
    def test_urls_are_fixed_apple_endpoints_with_validated_parts(self) -> None:
        with patch.object(transport, "read_json", return_value={}) as read:
            transport.lookup("111", "us")
            transport.search("Habit Tracker", "us")
            transport.chart("6013", "top-free", "us")
            transport.reviews("111", "us")
        urls = [call.args[0] for call in read.call_args_list]
        self.assertTrue(all(u.startswith("https://itunes.apple.com/") for u in urls))
        self.assertIn("/us/rss/topfreeapplications/limit=50/genre=6013/json", urls[2])
        self.assertIn("/us/rss/customerreviews/id=111/sortby=mostrecent/json", urls[3])
        self.assertEqual([call.args[1] for call in read.call_args_list[:3]], [{}, {}, {}])
        self.assertEqual(read.call_args_list[3].args[1], {"User-Agent": transport.BROWSER_USER_AGENT})

    def test_review_agent_switch_keeps_the_terms_choice_in_one_place(self) -> None:
        with patch.dict("os.environ", {"WMM_STORE_INTEL_REVIEWS_BROWSER_AGENT": "0"}):
            self.assertEqual(transport.review_headers(), {"User-Agent": transport.SERVICE_USER_AGENT})
        with patch.dict("os.environ", {"WMM_STORE_INTEL_REVIEWS_BROWSER_AGENT": "1"}):
            self.assertEqual(transport.review_headers(), {"User-Agent": transport.BROWSER_USER_AGENT})
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(transport.review_headers(), {"User-Agent": transport.BROWSER_USER_AGENT})

    def test_invalid_parts_never_reach_the_network(self) -> None:
        with patch.object(transport, "read_json") as read:
            for call in (
                lambda: transport.lookup("1/../2", "us"),
                lambda: transport.chart("6013", "top-free", "usa"),
                lambda: transport.reviews("x", "us"),
                lambda: transport.chart("60;13", "top-free", "us"),
            ):
                with self.assertRaises(Invalid):
                    call()
        read.assert_not_called()


class ReviewCacheTests(unittest.TestCase):
    """Stored reviews first, bounded retries on the live feed, and an honest age on whatever is served."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name) / "intel.sqlite", seed=False)
        self.store.save_app(
            "one", dict(name="Synthetic", release="b1", locale="en-US", currency="USD", store_app_id="9")
        )
        self.now = START
        self.slept: list[float] = []

    def intel(self, payloads: list) -> tuple[Any, Any]:
        class Source:
            def __init__(self, queue):
                self.queue = list(queue)
                self.calls = 0

            def reviews(self, store_app_id, country):
                self.calls += 1
                return self.queue.pop(0) if len(self.queue) > 1 else self.queue[0]

        source = Source(payloads)
        intel = module.StoreIntel(self.store, lambda: self.now, source, sleep=self.slept.append)
        return intel, source

    def test_a_stored_set_is_served_before_fetching_again(self) -> None:
        intel, source = self.intel([reviews()])
        first = intel.reviews("one", "111", "us")
        self.assertEqual((first["source"], first["attempts"], len(first["rows"])), ("live", 1, 3))
        second = intel.reviews("one", "111", "us")
        self.assertEqual(second["source"], "store")
        self.assertFalse(second["fetched"])
        self.assertEqual(source.calls, 1)
        self.assertEqual(len(second["rows"]), 3)

    def test_an_empty_feed_is_retried_with_backoff(self) -> None:
        empty = {"feed": {"entry": []}}
        intel, source = self.intel([empty, empty, reviews()])
        out = intel.reviews("one", "111", "us")
        self.assertEqual((out["source"], out["attempts"], len(out["rows"])), ("live", 3, 3))
        self.assertEqual(source.calls, 3)
        self.assertEqual(len(self.slept), 2)

    def test_a_stale_set_is_served_when_the_feed_goes_quiet(self) -> None:
        empty = {"feed": {"entry": []}}
        intel, _ = self.intel([reviews()])
        intel.reviews("one", "111", "us")
        self.now = START + timedelta(days=3)
        stale_intel, _ = self.intel([empty])
        out = stale_intel.reviews("one", "111", "us")
        self.assertEqual((out["source"], out["stale"], len(out["rows"])), ("store", True, 3))
        self.assertGreater(out["age_hours"], 24)
        self.assertIn("serving the stored set", out["note"])

    def test_an_empty_fetch_is_never_reported_as_no_reviews(self) -> None:
        empty = {"feed": {"entry": []}}
        intel, _ = self.intel([empty])
        out = intel.reviews("one", "111", "us")
        self.assertEqual((out["source"], out["rows"]), ("none", []))
        self.assertEqual(out["attempts"], 3)
        self.assertIn("not evidence that the app has no reviews", out["note"])

    def test_review_topics_carry_the_age_and_source(self) -> None:
        intel, _ = self.intel([reviews()])
        out = intel.review_topics("one", "111", "us")
        self.assertEqual((out["review_source"], out["review_age_hours"], out["sample"]), ("live", 0.0, 3))
        self.assertEqual(out["review_attempts"], 1)


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name) / "intel.sqlite", seed=False)
        for name in ("sample-one", "sample-two"):
            self.store.save_app(
                name, dict(name="Synthetic app", release="build-1", locale="en-US", currency="USD", store_app_id="123")
            )
        self.now = START
        self.source = Source()
        self.intel = StoreIntel(self.store, lambda: self.now, self.source)

    QUERIES = {
        "store_intel_snapshots": "SELECT count(*) FROM store_intel_snapshots WHERE app_id=?",
        "store_intel_keyword_ranks": "SELECT count(*) FROM store_intel_keyword_ranks WHERE app_id=?",
    }

    def count(self, table: str, app_id: str) -> int:
        with connection(self.store.path) as db:
            return db.execute(self.QUERIES[table], (app_id,)).fetchone()[0]

    def test_migration_creates_scoped_tables_with_foreign_keys(self) -> None:
        with connection(self.store.path) as db:
            self.assertIn(4, [row["version"] for row in migrations.applied(db)])
            for table in ("store_intel_snapshots", "store_intel_keyword_ranks", "store_intel_review_runs"):
                keys = db.execute("SELECT * FROM pragma_foreign_key_list(?)", (table,)).fetchall()
                self.assertEqual([(k["table"], k["from"]) for k in keys], [("apps", "app_id")])

    def test_snapshots_are_per_app_and_idempotent(self) -> None:
        self.source.charts = [chart([1, 2, 3])]
        first = self.intel.snapshot("sample-one", "6013", "top-free", "us")
        self.assertEqual((first["rows"], first["external_writes"]), (3, False))
        self.intel.snapshot("sample-one", "6013", "top-free", "us")
        self.assertEqual(self.count("store_intel_snapshots", "sample-one"), 3)
        self.assertEqual(self.count("store_intel_snapshots", "sample-two"), 0)

    def test_unknown_app_writes_nothing(self) -> None:
        self.source.charts = [chart([1])]
        with self.assertRaises(KeyError):
            self.intel.snapshot("missing", "6013", "top-free", "us")
        with self.assertRaises(Invalid):
            self.intel.snapshot("BAD ID", "6013", "top-free", "us")

    def test_movers_need_two_snapshots_then_report_direction(self) -> None:
        self.source.charts = [chart([1, 2, 3])]
        self.intel.snapshot("sample-one", "6013", "top-free", "us")
        self.assertIn("note", self.intel.movers("sample-one", "6013", "top-free", "us"))
        self.now = START + timedelta(days=1)
        self.source.charts = [chart([3, 2, 1])]
        self.intel.snapshot("sample-one", "6013", "top-free", "us")
        result = self.intel.movers("sample-one", "6013", "top-free", "us", 7)
        self.assertEqual({m["store_app_id"]: m["delta"] for m in result["movers"]}, {"1": -2, "3": 2})
        other = self.intel.movers("sample-two", "6013", "top-free", "us")
        self.assertEqual(other["movers"], [])

    def test_movers_ignore_snapshots_outside_the_window(self) -> None:
        self.source.charts = [chart([1, 2])]
        self.intel.snapshot("sample-one", "6013", "top-free", "us")
        self.now = START + timedelta(days=40)
        self.source.charts = [chart([2, 1])]
        self.intel.snapshot("sample-one", "6013", "top-free", "us")
        self.assertIn("note", self.intel.movers("sample-one", "6013", "top-free", "us", 7))

    def test_snapshot_bound_is_enforced_before_writing(self) -> None:
        self.source.charts = [chart([1, 2])]
        with patch.object(module, "MAX_SNAPSHOT_ROWS", 1), self.assertRaises(Invalid):
            self.intel.snapshot("sample-one", "6013", "top-free", "us")
        self.assertEqual(self.count("store_intel_snapshots", "sample-one"), 0)

    def test_keyword_rank_history_and_missing_rank(self) -> None:
        self.source.search_results = {"results": [{"trackId": 7}, {"trackId": 111}]}
        first = self.intel.track_keyword("sample-one", "Habit", "111", "us")
        self.assertEqual((first["rank"], first["prev"], first["keyword"]), (2, None, "habit"))
        self.now = START + timedelta(days=1)
        self.source.search_results = {"results": [{"trackId": 111}]}
        second = self.intel.track_keyword("sample-one", "habit", "111", "us")
        self.assertEqual((second["rank"], second["prev"], second["delta"]), (1, 2, 1))
        self.source.search_results = {"results": [{"trackId": 7}]}
        self.now = START + timedelta(days=2)
        lost = self.intel.track_keyword("sample-one", "habit", "111", "us")
        self.assertEqual((lost["rank"], lost["delta"]), (None, None))
        self.assertEqual(self.count("store_intel_keyword_ranks", "sample-two"), 0)

    def test_review_topics_are_saved_and_labeled_word_count(self) -> None:
        result = self.intel.review_topics("sample-one", "111", "us")
        self.assertEqual((result["method"], result["sample"], result["app_id"]), ("word-count", 3, "sample-one"))
        with connection(self.store.path) as db:
            row = db.execute("SELECT topics FROM store_intel_review_runs WHERE app_id='sample-one'").fetchone()
        self.assertEqual(json.loads(row[0])["sample"], 3)

    def test_audit_requires_the_exact_app_back(self) -> None:
        self.assertEqual(self.intel.aso_audit("sample-one", "111", "us")["score"], 100)
        self.source.lookup_payload = listing(trackId=999)
        with self.assertRaises(Invalid):
            self.intel.aso_audit("sample-one", "111", "us")
        self.source.lookup_payload = {"resultCount": 0, "results": []}
        with self.assertRaises(Invalid):
            self.intel.aso_audit("sample-one", "111", "us")

    def test_revenue_model_is_scoped_to_a_real_app_and_labeled(self) -> None:
        result = self.intel.revenue_model("sample-one", [{"rank": 5}], 9.99, "us")
        self.assertIs(result["estimate_modeled"], True)
        with self.assertRaises(KeyError):
            self.intel.revenue_model("missing", [{"rank": 5}], 9.99, "us")


if __name__ == "__main__":
    unittest.main()
