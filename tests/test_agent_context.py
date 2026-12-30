"""Selected-app source privacy, bounds and current readiness derivation."""

import tempfile
import time
import unittest
from pathlib import Path
from typing import cast
from unittest.mock import patch

from mission_control.agent_context import snapshot
from mission_control.agent_contract import draft, prompt
from mission_control.common import Invalid, canonical
from mission_control.db import connection
from mission_control.store import Store


def sources(value: dict[str, object]) -> list[dict[str, object]]:
    """Narrow the snapshot source list once for the assertions below."""
    return cast(list[dict[str, object]], value["sources"])


def data_of(entry: dict[str, object]) -> dict[str, object]:
    return cast(dict[str, object], entry["data"])


class ContextTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "context.sqlite3")

    def test_snapshot_stage_source_public_facts_and_no_private_manifest(self):
        app = self.store.app("sample-one")
        app["data"].update(brand_source="Owner theme", conversation="PRIVATE_CONVERSATION")
        with patch.object(self.store, "app", return_value=app):
            value = snapshot(self.store, "sample-one")
        text = canonical(value)
        self.assertEqual(len(sources(value)), 18)
        self.assertEqual(data_of(sources(value)[0])["brand_source"], "Owner theme")
        self.assertNotIn("PRIVATE_CONVERSATION", text)
        self.assertEqual(data_of(sources(value)[0])["authorized_spend_minor"], 0)
        self.assertTrue(
            all(
                data_of(s)["access"] == "NOT_CHECKED"
                for s in sources(value)
                if s["id"] in ("release_observation", "subscription_observation")
            )
        )

    def test_saved_sources_excludes_review_text_and_private_locations(self):
        self.store.save_record(
            "sample-one",
            dict(
                kind="review",
                title="PRIVATE REVIEW",
                source="PRIVATE SOURCE",
                data=dict(confirmed=True, severity="P0", text="PRIVATE CUSTOMER"),
            ),
        )
        value = snapshot(self.store, "sample-one")
        self.assertNotIn("PRIVATE", canonical(value))
        stage = next(s for s in sources(value) if s["id"] == "stage_5")
        self.assertEqual(data_of(stage)["status"], "BLOCKED")
        self.assertGreater(cast(int, data_of(stage)["missing_count"]), 0)

    def test_other_app_and_agent_jobs_cannot_change_context(self):
        """A live agent run, another app rows and job payloads stay out of this app context."""
        before = snapshot(self.store, "sample-one")
        self.store.save_record(
            "sample-two", dict(kind="claim", title="Private other app", source="OTHER_APP", data=dict(result="FAIL"))
        )
        with connection(self.store.path, write=True) as db:
            db.execute(
                "INSERT INTO jobs(id,app_id,action,data,status,created,updated,request_key,attempts,lease) VALUES('synthetic','sample-one','agent_run','{}','RUNNING','now','now','synthetic',1,?)",
                (time.time() + 600,),
            )
        self.assertEqual(snapshot(self.store, "sample-one"), before)

    def test_expired_agent_run_lease_is_reported_blocked_without_its_payload(self) -> None:
        """A worker that died mid-inference must not leave a silently RUNNING run the owner never sees."""
        with connection(self.store.path, write=True) as db:
            db.execute(
                "INSERT INTO jobs(id,app_id,action,data,status,created,updated,request_key,attempts,lease) VALUES('stale','sample-one','agent_run',?,'RUNNING','now','now','stale',1,?)",
                ('{"envelope":{"task":"PRIVATE TASK TEXT"}}', time.time() - 180),
            )
        value = snapshot(self.store, "sample-one")
        run = next(s for s in sources(value) if s["id"] == "interrupted_agent_run")
        self.assertEqual(run["classification"], "LOCAL_JOB_LEDGER_DERIVATION")
        self.assertEqual(data_of(run)["status"], "BLOCKED")
        self.assertEqual(data_of(run)["reason"], "LEASE_EXPIRED")
        self.assertEqual(data_of(run)["job_id"], "stale")
        self.assertEqual(data_of(run)["attempts"], 1)
        self.assertIn("not replayed", cast(str, data_of(run)["next_action"]))
        self.assertNotIn("PRIVATE TASK TEXT", canonical(value))
        with connection(self.store.path, write=True) as db:
            db.execute("UPDATE jobs SET lease=? WHERE id='stale'", (time.time() - 5,))
        renewed = snapshot(self.store, "sample-one")
        self.assertFalse(any(s["id"] == "interrupted_agent_run" for s in sources(renewed)))

    def test_record_change_invalidates_fingerprint_without_raw_content(self):
        before = snapshot(self.store, "sample-one")
        self.store.save_record(
            "sample-one",
            dict(kind="claim", title="PRIVATE TITLE", source="PRIVATE URL", data=dict(result="FAIL", release="other")),
        )
        after = snapshot(self.store, "sample-one")
        self.assertNotEqual(after["evidence_fingerprint"], before["evidence_fingerprint"])
        self.assertNotIn("PRIVATE", canonical(after))

    def test_indexed_and_snapshot_overflow_offer_repair(self):
        with patch("mission_control.agent_context.LIMIT", 0), self.assertRaisesRegex(Invalid, "narrow or archive"):
            self.store.save_record("sample-one", dict(kind="claim", title="Synthetic", source="Synthetic", data={}))
            snapshot(self.store, "sample-one")
        with patch("mission_control.agent_context.MAX_CHARS", 100), self.assertRaisesRegex(Invalid, "shorten public"):
            snapshot(self.store, "sample-one")

    def test_citations_require_exact_approved_sources(self):
        value = dict(
            summary="Plan",
            items=[dict(title="Test", detail="Proposed", source_ids=["stage_2", "app_manifest"])],
            unknowns=[],
        )
        self.assertEqual(draft(value, ("stage_2", "app_manifest")), value)
        with self.assertRaises(Invalid):
            draft(value, ("app_manifest",))

    def test_prompt_utf8_boundary_is_checked_before_any_model_request(self):
        app = self.store.app("sample-one")
        context = dict(sources=[dict(id="app_manifest", data="界" * 11000)])
        with self.assertRaisesRegex(Invalid, "shorten public facts"):
            prompt(app, "campaign_plan", context=context)

    def test_provider_source_preserves_pending_then_latest_failure(self):
        from tests.test_release_pipeline import ReleasePipeline, observed

        helper = ReleasePipeline()
        helper.setUp()
        self.addCleanup(helper.tearDown)
        job = helper.queue_read(observed("WAITING_FOR_REVIEW"))
        helper.select(job)
        first = snapshot(helper.store, "sample-one")
        release = next(s for s in sources(first) if s["id"] == "release_observation")
        self.assertEqual(data_of(release)["state"], "REVIEW_PENDING")
        self.assertEqual(data_of(release)["access"], "NOT_CHECKED")
        helper.queue_read(failure=Invalid("PRIVATE PROVIDER DIAGNOSTIC"))
        latest = snapshot(helper.store, "sample-one")
        release = next(s for s in sources(latest) if s["id"] == "release_observation")
        self.assertEqual(data_of(release)["state"], "READ_BLOCKED")
        self.assertNotIn("PRIVATE", canonical(latest))
        self.assertNotEqual(first["evidence_fingerprint"], latest["evidence_fingerprint"])


if __name__ == "__main__":
    unittest.main()
