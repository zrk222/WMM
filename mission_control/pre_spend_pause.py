"""Bind one owner-approved Pre-Spend Guard pause proposal to an exact campaign intent.

The pause rules in `pre_spend.pause_proposals` only propose. This module turns a
proposal the owner has actually approved into the exact request the existing
`campaign.pause` gateway accepts, and refuses anything that drifted since the
approval: a different proposal, a changed cost, a different campaign intent, an
expired approval, or a proposal that was never a pause.

It performs no effect. The gateway still owns the call and its readback receipt,
and that readback is the only proof a campaign actually paused.
"""

from __future__ import annotations

import re

from .common import Invalid, digest, iso_time, required
from .social_contract import reference

APPROVAL_SCHEMA = "wmm.pre-spend.pause-approval.v1"
INTENT_SCHEMA = "wmm.pre-spend.pause-intent.v1"
HASH = re.compile(r"[a-f0-9]{64}")
PROPOSAL_KEYS = {"id", "rule_id", "priority", "status", "action", "tool", "reason", "requires", "cooldown"}
PAUSE_TOOL = "campaign.pause"
OWNER_APPROVAL = "OWNER_APPROVAL_OF_THIS_PAUSE"


def _hash(value: object, label: str) -> str:
    if not isinstance(value, str) or not HASH.fullmatch(value):
        raise Invalid("Use a lowercase SHA-256 " + label)
    return value


def _proposal(value: object) -> dict:
    if not isinstance(value, dict) or set(value) < PROPOSAL_KEYS:
        raise Invalid("Provide a saved pause proposal")
    if value.get("tool") != PAUSE_TOOL:
        raise Invalid("Only a campaign.pause proposal can be bound here")
    if value.get("status") != "PROPOSED":
        raise Invalid("Only a proposed pause can be approved")
    requires = value.get("requires")
    if not isinstance(requires, list) or OWNER_APPROVAL not in requires:
        raise Invalid("This proposal does not carry the owner pause approval")
    cost = value.get("cost")
    campaign = value.get("campaign")
    if not isinstance(cost, dict) or not isinstance(campaign, dict) or "id" not in campaign:
        raise Invalid("A pause proposal needs its cost block and campaign")
    return value


def approval(
    proposal: object,
    *,
    owner: str,
    approved_at: str,
    expires_at: str,
    scope_id: str,
    intent_id: str,
    request_hash: str,
) -> dict:
    """Record the owner's approval of this exact proposal and its exact destination."""
    saved = _proposal(proposal)
    approver = required(owner, "Approver", 200)
    approved = iso_time(approved_at)
    expires = iso_time(expires_at)
    if expires <= approved:
        raise Invalid("The approval must expire after it was given")
    record = {
        "schema": APPROVAL_SCHEMA,
        "proposal_id": saved["id"],
        "rule_sha256": _hash(saved.get("rule_sha256"), "rule hash"),
        "cost_sha256": digest(saved["cost"]),
        "campaign_id": required(saved["campaign"]["id"], "Campaign", 200),
        "approved_by": approver,
        "approved_at": approved_at,
        "expires_at": expires_at,
        "scope_id": reference(scope_id),
        "intent_id": reference(intent_id),
        "request_hash": _hash(request_hash, "request hash"),
    }
    return {**record, "sha256": digest(record)}


def pause_intent(proposal: object, record: object, *, observed_at: str) -> dict:
    """Produce the exact pause request, refusing anything that moved since approval."""
    saved = _proposal(proposal)
    if not isinstance(record, dict) or record.get("schema") != APPROVAL_SCHEMA:
        raise Invalid("Provide a saved pause approval")
    stored = {key: value for key, value in record.items() if key != "sha256"}
    if digest(stored) != record.get("sha256"):
        raise Invalid("The pause approval does not match its own fingerprint")
    if iso_time(observed_at) >= iso_time(record["expires_at"]):
        raise Invalid("The pause approval has expired")
    if saved["id"] != record["proposal_id"]:
        raise Invalid("This approval belongs to another proposal")
    if digest(saved["cost"]) != record["cost_sha256"]:
        raise Invalid("The cost at stake changed since the owner approved it")
    if _hash(saved.get("rule_sha256"), "rule hash") != record["rule_sha256"]:
        raise Invalid("The pause rule changed since the owner approved it")
    if required(saved["campaign"]["id"], "Campaign", 200) != record["campaign_id"]:
        raise Invalid("The campaign changed since the owner approved it")
    intent = {
        "schema": INTENT_SCHEMA,
        "request": {"scope_id": record["scope_id"], "intent_id": record["intent_id"]},
        "request_hash": record["request_hash"],
        "proposal_id": saved["id"],
        "approval_sha256": record["sha256"],
        "cost": saved["cost"],
        "expires_at": record["expires_at"],
        "observed_at": observed_at,
        "boundaries": [
            "This is the approved request, not the effect: the gateway performs the pause, "
            "and its readback is the proof.",
            "A pause stops future spend; it refunds nothing already spent.",
        ],
    }
    return {**intent, "sha256": digest(intent)}


RECEIPT_SCHEMA = "wmm.pre-spend.pause-receipt.v1"


def gateway_body(intent: object, *, observed_at: str) -> dict:
    """Return exactly the body the campaign pause action accepts, or refuse."""
    from .campaign_access import FIELDS

    if not isinstance(intent, dict) or intent.get("schema") != INTENT_SCHEMA:
        raise Invalid("Provide a saved pause intent")
    stored = {key: value for key, value in intent.items() if key != "sha256"}
    if digest(stored) != intent.get("sha256"):
        raise Invalid("The pause intent does not match its own fingerprint")
    if iso_time(observed_at) >= iso_time(intent["expires_at"]):
        raise Invalid("The pause approval expired before the pause was sent")
    request = intent["request"]
    if not isinstance(request, dict) or set(request) != set(FIELDS["pause"]):
        raise Invalid("The pause request does not carry the gateway's exact fields")
    body = {"scope_id": reference(request["scope_id"]), "intent_id": reference(request["intent_id"])}
    if set(body) != set(FIELDS["pause"]):
        raise Invalid("The pause body drifted from the gateway contract")
    return body


def receipt(intent: object, result: object) -> dict:
    """Tie the gateway's own result to the proposal that was approved."""
    if not isinstance(intent, dict) or intent.get("schema") != INTENT_SCHEMA:
        raise Invalid("Provide a saved pause intent")
    if not isinstance(result, dict) or not result:
        raise Invalid("Provide the gateway's result")
    status = result.get("status")
    if not isinstance(status, str) or not status:
        raise Invalid("The gateway result carries no status")
    record = {
        "schema": RECEIPT_SCHEMA,
        "proposal_id": intent["proposal_id"],
        "approval_sha256": intent["approval_sha256"],
        "intent_sha256": intent["sha256"],
        "scope_id": intent["request"]["scope_id"],
        "intent_id": intent["request"]["intent_id"],
        "request_hash": intent["request_hash"],
        "cost": intent["cost"],
        "status": status,
        "result_sha256": digest(result),
        "boundaries": [
            "The gateway's provider readback is the proof the campaign paused; this receipt records what it returned.",
            "A pause stops future spend; it refunds nothing already spent.",
        ],
    }
    return {**record, "sha256": digest(record)}
