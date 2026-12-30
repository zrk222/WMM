"""Owner-scoped saving and reading of the Pre-Spend Guard's artifacts.

The guard's parts are pure: parse an export, score terms, build a card. This is
where they become durable for one owner of one app, with each artifact stored
under its own fingerprint so a card can always name the inventory and the scoring
it was built from.

Nothing here spends, pauses or calls a provider.
"""

from __future__ import annotations

import json

from .common import Invalid, canonical, digest, now, required, uid
from .db import connection
from .pre_spend import candidates, editor_export, inventory, parse_export, score_terms, waste_card
from .review_access import member
from .store import Store

UPLOAD_KEYS = {"export_text", "source", "currency", "minimum_window_days"}
SCORE_KEYS = {"inventory_sha256", "scores", "model", "scored_at"}
CARD_KEYS = {"inventory_sha256", "scoring_sha256", "policy", "destinations", "expiry"}


def _exact(value: object, keys: set[str], label: str) -> dict:
    if not isinstance(value, dict) or set(value) != keys:
        raise Invalid("Use the exact " + label + " fields")
    return value


def _owner(store: Store, app_id: str, owner: str) -> str:
    """Only a verified owner of this app may save or read its guard artifacts."""
    if not isinstance(owner, str) or not owner.strip():
        raise PermissionError("A verified owner is required")
    with connection(store.path) as db:
        member(db, app_id, owner, "OWNER")
    return owner


def _artifact(value: str) -> dict:
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError) as exc:
        raise Invalid("The saved artifact is unreadable") from exc
    if not isinstance(parsed, dict):
        raise Invalid("The saved artifact is malformed")
    return parsed


def upload(store: Store, app_id: str, owner: str, body: object) -> dict:
    """Parse one search-term export and save it as this owner's inventory."""
    _owner(store, app_id, owner)
    data = _exact(body, UPLOAD_KEYS, "inventory upload")
    if not isinstance(data["export_text"], str):
        raise Invalid("Submit the export as text")
    rows = parse_export(data["export_text"])
    artifact = inventory(
        rows,
        app_id=app_id,
        source=data["source"],
        currency=data["currency"],
        minimum_window_days=data["minimum_window_days"],
    )
    record_id = uid()
    with connection(store.path) as db:
        db.execute(
            "INSERT INTO pre_spend_inventories VALUES(?,?,?,?,?,?,?,?,?)",
            (
                app_id,
                owner,
                record_id,
                artifact["source"],
                artifact["currency"],
                artifact["minimum_window_days"],
                canonical(artifact),
                artifact["sha256"],
                now(),
            ),
        )
    return {"id": record_id, "sha256": artifact["sha256"], "totals": artifact["totals"]}


def score(store: Store, app_id: str, owner: str, body: object) -> dict:
    """Score the terms of one saved inventory and save the scoring beside it."""
    _owner(store, app_id, owner)
    data = _exact(body, SCORE_KEYS, "scoring")
    fingerprint = required(data["inventory_sha256"], "Inventory fingerprint", 64)
    with connection(store.path) as db:
        row = db.execute(
            "SELECT artifact FROM pre_spend_inventories WHERE app_id=? AND owner=? AND sha256=?",
            (app_id, owner, fingerprint),
        ).fetchone()
    if row is None:
        raise Invalid("That inventory fingerprint is not saved for this app")
    saved = _artifact(row["artifact"])
    artifact = score_terms(
        [item["term"] for item in saved["rows"]],
        data["scores"],
        model=data["model"],
        scored_at=data["scored_at"],
    )
    record_id = uid()
    with connection(store.path) as db:
        db.execute(
            "INSERT INTO pre_spend_scores VALUES(?,?,?,?,?,?,?,?)",
            (
                app_id,
                owner,
                record_id,
                fingerprint,
                artifact["model"],
                canonical(artifact),
                artifact["sha256"],
                now(),
            ),
        )
    return {"id": record_id, "sha256": artifact["sha256"], "count": len(artifact["scores"])}


def card(store: Store, app_id: str, owner: str, body: object) -> dict:
    """Build the waste card and the negative sheet from two saved artifacts."""
    _owner(store, app_id, owner)
    data = _exact(body, CARD_KEYS, "waste card")
    inventory_sha = required(data["inventory_sha256"], "Inventory fingerprint", 64)
    scoring_sha = required(data["scoring_sha256"], "Scoring fingerprint", 64)
    with connection(store.path) as db:
        inventory_row = db.execute(
            "SELECT artifact FROM pre_spend_inventories WHERE app_id=? AND owner=? AND sha256=?",
            (app_id, owner, inventory_sha),
        ).fetchone()
        scoring_row = db.execute(
            "SELECT artifact, inventory_sha256 FROM pre_spend_scores WHERE app_id=? AND owner=? AND sha256=?",
            (app_id, owner, scoring_sha),
        ).fetchone()
    if inventory_row is None or scoring_row is None:
        raise Invalid("Save the inventory and the scoring before building a card")
    if scoring_row["inventory_sha256"] != inventory_sha:
        raise Invalid("That scoring belongs to another inventory")
    result = candidates(_artifact(inventory_row["artifact"]), _artifact(scoring_row["artifact"]), data["policy"])
    saved = waste_card(result, expiry=data["expiry"], destinations=data["destinations"])
    return {"card": saved, "sheet": editor_export(saved), "sha256": saved["sha256"]}


def saved(store: Store, app_id: str, owner: str) -> dict:
    """List the fingerprints this owner can build a card from."""
    _owner(store, app_id, owner)
    with connection(store.path) as db:
        inventories = [
            {"id": row["id"], "sha256": row["sha256"], "source": row["source"], "created": row["created"]}
            for row in db.execute(
                "SELECT id,sha256,source,created FROM pre_spend_inventories WHERE app_id=? AND owner=? "
                "ORDER BY created DESC",
                (app_id, owner),
            )
        ]
        scores = [
            {
                "id": row["id"],
                "sha256": row["sha256"],
                "inventory_sha256": row["inventory_sha256"],
                "created": row["created"],
            }
            for row in db.execute(
                "SELECT id,sha256,inventory_sha256,created FROM pre_spend_scores WHERE app_id=? AND owner=? "
                "ORDER BY created DESC",
                (app_id, owner),
            )
        ]
    return {"inventories": inventories, "scores": scores, "digest": digest([inventories, scores])}
