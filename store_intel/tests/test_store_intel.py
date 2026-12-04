"""Offline unit tests for store_intel. Stdlib unittest, no network.
Run from the store_intel directory:  python -m unittest discover -s tests -v"""

import datetime
import json
import os
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import engine
import ops_enhance
import pierce
import revenue
import signals


def _seed(db, days_and_orders, category="6015", feed="top-grossing", sf="us"):
    engine.DB = db
    con = engine.init_db()
    now = datetime.datetime.utcnow()
    for days_ago, order in days_and_orders:
        ts = (now - datetime.timedelta(days=days_ago)).isoformat(timespec="seconds")
        for rank, app in enumerate(order, 1):
            con.execute(
                "INSERT INTO snapshots VALUES (?,?,?,?,?,?,?,?)", (ts, sf, category, feed, rank, app, "n" + app, 0)
            )
    con.commit()
    con.close()


class MoversTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self._db = engine.DB

    def tearDown(self) -> None:
        engine.DB = self._db

    def test_riser_and_faller_caught_oldest_vs_latest(self) -> None:
        base = [f"A{i}" for i in range(1, 13)]
        mid = base[:]
        mid.insert(1, mid.pop(11))  # A12 -> rank 2
        last = mid[:]
        last.insert(0, last.pop(11))  # A11 -> rank 1
        _seed(self.tmp / "t.db", [(20, base), (10, mid), (0, last)])
        res = engine.movers("6015", "top-grossing", "us", 30)
        by = {m["app_id"]: m for m in res["movers"]}
        self.assertEqual(by["A12"]["rank_then"], 12)
        self.assertEqual(by["A12"]["rank_now"], 3)
        self.assertEqual(by["A12"]["delta"], 9)  # large riser is reported
        self.assertEqual(res["movers"][0]["app_id"], "A11")  # 11 -> 1, sorted by absolute change
        self.assertTrue(all(m["name"] for m in res["movers"]))
        self.assertLess(by["A1"]["delta"], 0)  # faller still reported

    def test_single_snapshot_returns_note_not_invented_history(self) -> None:
        _seed(self.tmp / "t.db", [(0, ["A", "B"])])
        res = engine.movers("6015", "top-grossing", "us", 30)
        self.assertEqual(res["movers"], [])
        self.assertIn("at least 2 snapshots", res["note"])

    def test_entrants_and_exits(self) -> None:
        _seed(self.tmp / "t.db", [(5, ["A", "B", "C"]), (0, ["A", "D", "B"])])
        res = engine.movers("6015", "top-grossing", "us", 30)
        self.assertEqual([e["app_id"] for e in res["entrants"]], ["D"])
        self.assertEqual([e["app_id"] for e in res["exits"]], ["C"])

    def test_window_excludes_old_snapshots(self) -> None:
        _seed(self.tmp / "t.db", [(40, ["A", "B"]), (3, ["B", "A"]), (0, ["B", "A"])])
        res = engine.movers("6015", "top-grossing", "us", 7)
        self.assertEqual(res["movers"], [])  # in-window ranks unchanged

    def test_alert_default_window_sees_two_daily_snapshots(self) -> None:
        _seed(self.tmp / "t.db", [(1, ["A", "B", "C", "D"]), (0, ["D", "A", "B", "C"])])
        ops_enhance.ALERTS_CFG = self.tmp / "alerts.json"
        res = ops_enhance.movers_alerts(threshold=1)
        self.assertEqual([a["app_id"] for a in res["alerts"]], ["D"])


class RevenueTests(unittest.TestCase):
    def test_labelled_modeled_and_uncalibrated(self) -> None:
        out = revenue.revenue_estimate([{"app_id": "x", "rank": 1}])
        self.assertTrue(out["estimate_modeled"])
        self.assertFalse(out["calibrated"])
        self.assertIn("Uncalibrated", out["warning"])


class SignalsLabelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self._db = engine.DB
        signals.DB = self.tmp / "t.db"

    def tearDown(self) -> None:
        engine.DB = self._db

    def test_market_has_no_concentration_verdict(self) -> None:
        order = [f"A{i}" for i in range(1, 11)]
        _seed(signals.DB, [(2, order), (0, order)])
        res = signals.market()
        self.assertNotIn("interpretation", res)
        self.assertIn("rank_weight_concentration_index", res)
        self.assertIn("not market share", res["label"])

    def test_price_median_is_true_median_and_label_marked_heuristic(self) -> None:
        con = engine.init_db() if False else __import__("sqlite3").connect(signals.DB)
        con.execute("CREATE TABLE web_pierce(ts TEXT, app_id TEXT, storefront TEXT, payload TEXT)")
        con.execute(
            "INSERT INTO web_pierce VALUES (?,?,?,?)",
            ("t", "1", "us", json.dumps({"iap_ladder": [{"name": "a", "price": 9.99}, {"name": "b", "price": 49.99}]})),
        )
        con.commit()
        con.close()
        rows = signals.price_insights()
        assert isinstance(rows, list)
        row = rows[0]
        self.assertAlmostEqual(row["median"], 29.99)
        self.assertIn("strategy_label_heuristic", row)
        self.assertNotIn("strategy", row)


class PierceGateTests(unittest.TestCase):
    def test_off_by_default(self) -> None:
        os.environ.pop(pierce.ENABLE_ENV, None)
        with self.assertRaises(pierce.ExperimentalDisabled):
            pierce.appstore_web("1")
        with self.assertRaises(pierce.ExperimentalDisabled):
            pierce.play_scout("com.example")

    def test_enabled_parses_fixture_without_network(self) -> None:
        page = '{"ratingValue":4.6,"reviewCount":1200} "nameOfInAppPurchase":"Pro","price":9.99 , "nameOfInAppPurchase":"Max","price":49.99'
        real = pierce._get
        pierce._get = lambda url: page  # bypass network (and the gate inside _get)
        try:
            out = pierce.appstore_web("1")
        finally:
            pierce._get = real
        self.assertEqual(out["median_iap_price"], 29.99)
        self.assertEqual(out["parse_quality"], "partial-experimental")

    def test_user_agent_is_honest(self) -> None:
        self.assertNotIn("Mozilla", pierce.UA["User-Agent"])


class NicheAndSurfaceTests(unittest.TestCase):
    def test_niche_grid_uses_relabelled_fields_and_no_verdicts(self) -> None:
        import niche_grid

        tmp = pathlib.Path(tempfile.mkdtemp())
        order = [f"A{i}" for i in range(1, 11)]
        signals.DB = tmp / "t.db"
        _seed(signals.DB, [(2, order), (0, order)], category="6015")
        orig_dir = pathlib.Path(niche_grid.__file__).parent / "reports"
        existed = orig_dir.exists()
        try:
            res = niche_grid.grid("us")
        finally:
            if not existed:
                import shutil

                shutil.rmtree(orig_dir, ignore_errors=True)
        row = next(r for r in res["ranking"] if r["category"] == "6015")
        self.assertIn("concentration_index", row)
        self.assertIn(row["label_heuristic"], ("look-first", "middle", "look-last"))
        self.assertNotIn("verdict", row)
        self.assertNotIn("hhi", row)

    def test_mcp_has_no_play_deep_tool_and_cli_has_no_play_deep_command(self) -> None:
        import mcp_server

        names = {t["name"] for t in mcp_server.TOOLS}
        self.assertNotIn("play_deep_track", names)
        self.assertIn("keyword_track", names)
        self.assertNotIn("play_deep", pathlib.Path(mcp_server.__file__).read_text().replace("play_deep_track", ""))
        self.assertNotIn("import play_deep", (pathlib.Path(mcp_server.__file__).parent / "wmm.py").read_text())


class ImportTests(unittest.TestCase):
    def test_nightly_and_dashboard_import_without_play_module(self) -> None:
        import importlib

        for name in ("nightly", "dashboard"):
            importlib.import_module(name)
        self.assertNotIn("play_deep", sys.modules)

    def test_nightly_run_with_mocked_network(self) -> None:
        import nightly

        tmp = pathlib.Path(tempfile.mkdtemp())
        engine.DB = tmp / "i.db"
        ops_enhance.ALERTS_CFG = tmp / "a.json"
        ops_enhance.KW_DB = tmp / "k.db"
        nightly.REPORTS = tmp / "reports"
        nightly.REPORTS.mkdir()
        nightly.WATCH = tmp / "w.json"
        nightly.HERE = tmp
        engine._get = lambda url: {
            "feed": {
                "entry": [
                    {
                        "id": {"attributes": {"im:id": "1"}},
                        "title": {"label": "one"},
                        "price": {"attributes": {"amount": "0"}},
                    }
                ]
            }
        }
        res = nightly.run()
        self.assertTrue(pathlib.Path(res["report"]).exists())


if __name__ == "__main__":
    unittest.main()
