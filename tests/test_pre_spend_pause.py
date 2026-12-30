"""Approved pause proposals bound to an exact campaign intent, on synthetic data only."""

import unittest
import uuid

from mission_control.common import Invalid, digest
from mission_control.pre_spend_pause import approval, pause_intent

SCOPE = str(uuid.uuid4())
INTENT = str(uuid.uuid4())
REQUEST = "a" * 64


def proposal(**overrides: object) -> dict:
    value: dict[str, object] = {
        "id": "b" * 64,
        "rule_id": "pause.two_x_target",
        "priority": 900,
        "status": "PROPOSED",
        "action": "Pause campaign",
        "tool": "campaign.pause",
        "reason": "Cost per download is 3.00x the target after 20 days with no confirmed conversion",
        "requires": ["OWNER_APPROVAL_OF_THIS_PAUSE"],
        "cooldown": "P1D",
        "campaign": {"id": "camp-1", "name": "Brand Search", "status": "ACTIVE"},
        "cost": {
            "currency": "USD",
            "spend_minor": 90000,
            "cost_per_download_minor": 3000,
            "target_cost_per_download_minor": 1000,
            "multiple_of_target": "3.00",
            "basis": "PROVIDER_REPORTED_SPEND_AND_DOWNLOADS",
        },
        "rule_sha256": "c" * 64,
    }
    value.update(overrides)
    return value


def record(
    *,
    owner: str = "synthetic-owner",
    approved_at: str = "2026-12-30T09:00:00+00:00",
    expires_at: str = "2027-01-06T09:00:00+00:00",
    scope_id: str = SCOPE,
    intent_id: str = INTENT,
    request_hash: str = REQUEST,
) -> dict:
    return approval(
        proposal(),
        owner=owner,
        approved_at=approved_at,
        expires_at=expires_at,
        scope_id=scope_id,
        intent_id=intent_id,
        request_hash=request_hash,
    )


class ApprovalTest(unittest.TestCase):
    def test_records_the_exact_proposal_and_destination(self) -> None:
        saved = record()
        assert saved["proposal_id"] == "b" * 64
        assert saved["campaign_id"] == "camp-1"
        assert saved["cost_sha256"] == digest(proposal()["cost"])
        assert saved["scope_id"] == SCOPE

    def test_refuses_a_proposal_that_is_not_a_pause(self) -> None:
        with self.assertRaises(Invalid):
            approval(
                proposal(tool="campaign.publish"),
                **{
                    "owner": "o",
                    "approved_at": "2026-12-30T09:00:00+00:00",
                    "expires_at": "2027-01-06T09:00:00+00:00",
                    "scope_id": SCOPE,
                    "intent_id": INTENT,
                    "request_hash": REQUEST,
                },
            )

    def test_refuses_a_proposal_without_the_owner_approval_requirement(self) -> None:
        with self.assertRaises(Invalid):
            approval(
                proposal(requires=["SOMETHING_ELSE"]),
                **{
                    "owner": "o",
                    "approved_at": "2026-12-30T09:00:00+00:00",
                    "expires_at": "2027-01-06T09:00:00+00:00",
                    "scope_id": SCOPE,
                    "intent_id": INTENT,
                    "request_hash": REQUEST,
                },
            )

    def test_expiry_must_follow_the_approval(self) -> None:
        with self.assertRaises(Invalid):
            record(expires_at="2026-12-29T09:00:00+00:00")


class IntentTest(unittest.TestCase):
    def test_builds_the_exact_pause_request(self) -> None:
        intent = pause_intent(proposal(), record(), observed_at="2026-12-30T10:00:00+00:00")
        assert intent["request"] == {"scope_id": SCOPE, "intent_id": INTENT}
        assert intent["request_hash"] == REQUEST
        assert intent["cost"]["spend_minor"] == 90000

    def test_refuses_an_expired_approval(self) -> None:
        with self.assertRaises(Invalid):
            pause_intent(proposal(), record(), observed_at="2027-01-07T10:00:00+00:00")

    def test_refuses_a_different_proposal(self) -> None:
        with self.assertRaises(Invalid):
            pause_intent(proposal(id="d" * 64), record(), observed_at="2026-12-30T10:00:00+00:00")

    def test_refuses_a_changed_cost(self) -> None:
        changed = proposal(cost=dict(proposal()["cost"], spend_minor=95000))
        with self.assertRaises(Invalid):
            pause_intent(changed, record(), observed_at="2026-12-30T10:00:00+00:00")

    def test_refuses_a_changed_rule(self) -> None:
        with self.assertRaises(Invalid):
            pause_intent(proposal(rule_sha256="e" * 64), record(), observed_at="2026-12-30T10:00:00+00:00")

    def test_refuses_a_changed_campaign(self) -> None:
        moved = proposal(campaign={"id": "camp-2", "name": "Other", "status": "ACTIVE"})
        with self.assertRaises(Invalid):
            pause_intent(moved, record(), observed_at="2026-12-30T10:00:00+00:00")

    def test_refuses_a_tampered_approval(self) -> None:
        saved = record()
        saved["intent_id"] = str(uuid.uuid4())
        with self.assertRaises(Invalid):
            pause_intent(proposal(), saved, observed_at="2026-12-30T10:00:00+00:00")


if __name__ == "__main__":
    unittest.main()


class GatewayTest(unittest.TestCase):
    def intent(self, observed_at: str = "2026-12-30T10:00:00+00:00") -> dict:
        return pause_intent(proposal(), record(), observed_at=observed_at)

    def test_body_matches_the_gateway_contract(self) -> None:
        from mission_control.campaign_access import FIELDS
        from mission_control.pre_spend_pause import gateway_body

        body = gateway_body(self.intent(), observed_at="2026-12-30T10:05:00+00:00")
        assert set(body) == set(FIELDS["pause"])
        assert body["scope_id"] == SCOPE
        assert body["intent_id"] == INTENT

    def test_refuses_an_intent_past_its_approval_expiry(self) -> None:
        from mission_control.pre_spend_pause import gateway_body

        with self.assertRaises(Invalid):
            gateway_body(self.intent(), observed_at="2027-01-07T10:00:00+00:00")

    def test_refuses_a_tampered_intent(self) -> None:
        from mission_control.pre_spend_pause import gateway_body

        saved = self.intent()
        saved["request"] = {"scope_id": SCOPE, "intent_id": str(uuid.uuid4())}
        with self.assertRaises(Invalid):
            gateway_body(saved, observed_at="2026-12-30T10:05:00+00:00")

    def test_refuses_a_body_that_is_not_an_intent(self) -> None:
        from mission_control.pre_spend_pause import gateway_body

        with self.assertRaises(Invalid):
            gateway_body({"scope_id": SCOPE, "intent_id": INTENT}, observed_at="2026-12-30T10:05:00+00:00")

    def test_receipt_ties_the_result_to_the_proposal(self) -> None:
        from mission_control.pre_spend_pause import receipt

        saved = self.intent()
        saved_receipt = receipt(saved, {"status": "PAUSED_campaign", "intent_id": INTENT})
        assert saved_receipt["proposal_id"] == "b" * 64
        assert saved_receipt["intent_sha256"] == saved["sha256"]
        assert saved_receipt["status"] == "PAUSED_campaign"

    def test_receipt_refuses_a_result_without_a_status(self) -> None:
        from mission_control.pre_spend_pause import receipt

        with self.assertRaises(Invalid):
            receipt(self.intent(), {"intent_id": INTENT})

    def test_receipt_refuses_an_empty_result(self) -> None:
        from mission_control.pre_spend_pause import receipt

        with self.assertRaises(Invalid):
            receipt(self.intent(), {})
