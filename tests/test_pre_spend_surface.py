"""Owner-scoped Pre-Spend Guard artifacts on synthetic exports only."""

import tempfile
import unittest
from pathlib import Path

from mission_control.common import Invalid
from mission_control.pre_spend_surface import card, saved, score, upload
from mission_control.review_access import Access
from mission_control.store import Store

OWNER = {"principal": "github:987654", "login": "synthetic-owner"}
HEADER = "term,campaign,ad_group,window_start,window_end,impressions,clicks,spend_minor,conversions\n"
EXPORT = (
    HEADER
    + "journal app,Brand Search,Core,2026-12-06T00:00:00+00:00,2026-12-20T00:00:00+00:00,1000,40,900,0\n"
    + "decision app,Brand Search,Core,2026-12-06T00:00:00+00:00,2026-12-20T00:00:00+00:00,1000,40,900,0\n"
)
POLICY = {
    "schema": "wmm.pre-spend.policy.v1",
    "currency": "USD",
    "threshold": 5,
    "stop_patterns": [],
    "minimum_window_days": 7,
    "minimum_spend_minor": 0,
}


class SurfaceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "source/state.sqlite")
        self.store.app("sample-one")
        Access(self.store).bootstrap("sample-one", OWNER, {"confirm_owner": True})
        self.owner = OWNER["principal"]

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def upload(self, **overrides: object) -> dict:
        body = {
            "export_text": EXPORT,
            "source": "GOOGLE_ADS_SEARCH_TERMS",
            "currency": "USD",
            "minimum_window_days": 7,
        }
        body.update(overrides)
        return upload(self.store, "sample-one", self.owner, body)

    def score(self, inventory_sha: str) -> dict:
        return score(
            self.store,
            "sample-one",
            self.owner,
            {
                "inventory_sha256": inventory_sha,
                "scores": [
                    {"term": "journal app", "score": 2, "reason": "outside the buying criteria"},
                    {"term": "decision app", "score": 9, "reason": "the product's own job"},
                ],
                "model": "operating-agent",
                "scored_at": "2026-12-30T09:00:00+00:00",
            },
        )

    def test_full_upload_score_and_card(self) -> None:
        inventory = self.upload()
        assert inventory["totals"]["rows"] == 2
        scoring = self.score(inventory["sha256"])
        assert scoring["count"] == 2
        built = card(
            self.store,
            "sample-one",
            self.owner,
            {
                "inventory_sha256": inventory["sha256"],
                "scoring_sha256": scoring["sha256"],
                "policy": POLICY,
                "destinations": {"Brand Search": "Brand Search negatives"},
                "expiry": "2027-01-06T09:00:00+00:00",
            },
        )
        assert built["card"]["term_count"] == 1
        assert built["card"]["cost"]["spend_at_risk_minor"] == 900
        assert "journal app" in built["sheet"]

    def test_a_stranger_cannot_save_or_read(self) -> None:
        with self.assertRaises(PermissionError):
            upload(
                self.store,
                "sample-one",
                "github:111111",
                {
                    "export_text": EXPORT,
                    "source": "GOOGLE_ADS_SEARCH_TERMS",
                    "currency": "USD",
                    "minimum_window_days": 7,
                },
            )
        with self.assertRaises(PermissionError):
            saved(self.store, "sample-one", "github:111111")

    def test_scoring_an_unknown_inventory_is_refused(self) -> None:
        with self.assertRaises(Invalid):
            self.score("a" * 64)

    def test_a_card_from_another_inventory_is_refused(self) -> None:
        first = self.upload()
        second = self.upload(export_text=EXPORT.replace("journal app", "journal helper"))
        scoring = self.score(first["sha256"])
        with self.assertRaises(Invalid):
            card(
                self.store,
                "sample-one",
                self.owner,
                {
                    "inventory_sha256": second["sha256"],
                    "scoring_sha256": scoring["sha256"],
                    "policy": POLICY,
                    "destinations": {"Brand Search": "Brand Search negatives"},
                    "expiry": "2027-01-06T09:00:00+00:00",
                },
            )

    def test_saved_lists_what_this_owner_has(self) -> None:
        inventory = self.upload()
        self.score(inventory["sha256"])
        listing = saved(self.store, "sample-one", self.owner)
        assert len(listing["inventories"]) == 1
        assert len(listing["scores"]) == 1

    def test_exact_fields_are_required(self) -> None:
        with self.assertRaises(Invalid):
            upload(self.store, "sample-one", self.owner, {"export_text": EXPORT})


if __name__ == "__main__":
    unittest.main()
