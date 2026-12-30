"""Paid query inventory, saved intent scoring and a waste card; nothing spends or writes.

The Pre-Spend Guard answers one question with evidence: which paid queries were
bought, what did they cost, and which of them should have been stopped before the
money left. It reads exports the owner already has (Google Ads search-term
reports, Meta campaign reads, the App Store terms behind the rank series), scores
each net-new term against the app's stored goal, and turns the below-threshold and
stop-pattern terms into one approval card with the observed spend attached.

Three hard rules are enforced here rather than left to the caller:

* A term with a confirmed conversion is never flagged, whatever it scores.
* A row inside the minimum observation window is never scored or flagged; the
  money is still counted as observed spend, but no judgement is made on it.
* A missing fact stays missing. No score, spend or conversion is inferred, and an
  unflagged term is reported as unscored rather than as a zero.

Nothing in this module spends, pauses, mutates a provider or writes to disk. The
only artifact that leaves it is text: a card for the owner and a negative keyword
sheet in Google Ads Editor's column shape, which the owner reviews and applies.
"""

from __future__ import annotations

import csv
import io
from itertools import islice

from .common import Invalid, amount, digest, iso_time, required

INVENTORY_SCHEMA = "wmm.pre-spend.inventory.v1"
SCORING_SCHEMA = "wmm.pre-spend.scoring.v1"
POLICY_SCHEMA = "wmm.pre-spend.policy.v1"
CARD_SCHEMA = "wmm.pre-spend.waste-card.v1"
SOURCES = {"GOOGLE_ADS_SEARCH_TERMS", "META_CAMPAIGN_READ", "APP_STORE_SEARCH_TERMS"}
COLUMNS = (
    "term",
    "campaign",
    "ad_group",
    "window_start",
    "window_end",
    "impressions",
    "clicks",
    "spend_minor",
    "conversions",
)
MAX_ROWS = 20000
MAX_TERM = 400


def _count(value, name):
    if type(value) is not int or value < 0:
        raise Invalid(f"{name}: enter a nonnegative whole number")
    return value


def _csv_rows(text):
    """Parse a bounded export without touching the filesystem."""
    reader = csv.DictReader(io.StringIO(text.removeprefix("\ufeff"), newline=""), strict=True)
    try:
        headers = reader.fieldnames
        if not headers or any(not column for column in headers) or len(set(headers)) != len(headers):
            raise Invalid("CSV requires unique nonempty column headers")
        rows = list(islice(reader, MAX_ROWS + 1))
    except csv.Error as exc:
        raise Invalid("CSV export could not be parsed") from exc
    if len(rows) > MAX_ROWS:
        raise Invalid(f"CSV export exceeds {MAX_ROWS} rows; split the window")
    if any(None in row or None in row.values() for row in rows):
        raise Invalid("CSV rows must have one value per column")
    return rows


def parse_export(text: str) -> list[dict]:
    """Read a search-term export as text; unparseable money is rejected, never zeroed."""
    rows = []
    for index, row in enumerate(_csv_rows(text), start=2):
        missing = [column for column in COLUMNS if column not in row]
        if missing:
            raise Invalid("Row " + str(index) + " is missing " + ", ".join(missing))
        try:
            rows.append(
                {
                    "term": required(row["term"], "Term", MAX_TERM),
                    "campaign": required(row["campaign"], "Campaign", MAX_TERM),
                    "ad_group": required(row["ad_group"], "Ad group", MAX_TERM),
                    "window_start": row["window_start"],
                    "window_end": row["window_end"],
                    "impressions": _count(int(row["impressions"]), "Impressions"),
                    "clicks": _count(int(row["clicks"]), "Clicks"),
                    "spend_minor": amount(int(row["spend_minor"]), "Spend"),
                    "conversions": _count(int(row["conversions"]), "Conversions"),
                }
            )
        except ValueError as exc:
            raise Invalid("Row " + str(index) + " has a non-numeric metric") from exc
    if not rows:
        raise Invalid("The export has no data rows")
    return rows


def inventory(rows: list[dict], *, app_id: str, source: str, currency: str, minimum_window_days: int) -> dict:
    """Bind exported rows to one app, source and currency as hash-carrying evidence."""
    if source not in SOURCES:
        raise Invalid("Use a supported paid query source")
    if not isinstance(currency, str) or len(currency) != 3 or not currency.isupper():
        raise Invalid("Use a three-letter uppercase currency")
    if type(minimum_window_days) is not int or not 1 <= minimum_window_days <= 90:
        raise Invalid("Use a minimum observation window of 1-90 days")
    if not isinstance(rows, list) or not rows:
        raise Invalid("Provide at least one paid query row")
    saved, seen = [], set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != set(COLUMNS):
            raise Invalid("Use the exact paid query row fields")
        start, end = iso_time(row["window_start"]), iso_time(row["window_end"])
        if end <= start:
            raise Invalid("Every row needs a window that ends after it starts")
        days = (end - start).total_seconds() / 86400
        key = (row["term"].casefold(), row["campaign"], row["ad_group"], row["window_start"], row["window_end"])
        if key in seen:
            raise Invalid("Repeated query row for the same term, destination and window")
        seen.add(key)
        entry = {
            **{name: row[name] for name in COLUMNS},
            "window_days": round(days, 4),
            "mature": days >= minimum_window_days,
        }
        entry["row_sha256"] = digest(entry)
        saved.append(entry)
    saved.sort(key=lambda item: (item["campaign"], item["ad_group"], item["term"], item["window_start"]))
    report = {
        "schema": INVENTORY_SCHEMA,
        "app_id": app_id,
        "source": source,
        "currency": currency,
        "minimum_window_days": minimum_window_days,
        "rows": saved,
        "totals": {
            "rows": len(saved),
            "mature_rows": sum(row["mature"] for row in saved),
            "impressions": sum(row["impressions"] for row in saved),
            "clicks": sum(row["clicks"] for row in saved),
            "spend_minor": sum(row["spend_minor"] for row in saved),
            "conversions": sum(row["conversions"] for row in saved),
        },
        "boundaries": [
            "Imported observations only; a row is not total demand, organic rank or a customer.",
            "Conversions are the provider's reported count; they do not prove paid customers or return.",
            "An immature row is counted as spend and never scored.",
        ],
    }
    return {**report, "sha256": digest(report)}


def _policy(value):
    keys = {"schema", "currency", "threshold", "stop_patterns", "minimum_window_days", "minimum_spend_minor"}
    if not isinstance(value, dict) or set(value) != keys or value["schema"] != POLICY_SCHEMA:
        raise Invalid("Use the exact Pre-Spend Guard policy fields")
    if type(value["threshold"]) is not int or not 1 <= value["threshold"] <= 10:
        raise Invalid("Use an intent threshold from 1 to 10")
    patterns = value["stop_patterns"]
    if (
        not isinstance(patterns, list)
        or len(patterns) > 50
        or any(not isinstance(item, str) or not item.strip() or len(item) > 100 for item in patterns)
    ):
        raise Invalid("Use up to 50 stop patterns of 1-100 characters")
    return {
        "schema": POLICY_SCHEMA,
        "currency": value["currency"],
        "threshold": value["threshold"],
        "stop_patterns": [item.strip().casefold() for item in patterns],
        "minimum_window_days": value["minimum_window_days"],
        "minimum_spend_minor": amount(value["minimum_spend_minor"], "Minimum spend"),
    }


def score_terms(terms: list[str], scores: list[dict], *, model: str, scored_at: str) -> dict:
    """Record the agent's intent scores with their reasons, and refuse an unsupported one."""
    if not isinstance(model, str) or not model.strip() or len(model) > 120:
        raise Invalid("Name the model that scored the terms")
    iso_time(scored_at)
    wanted = {term.casefold() for term in terms}
    if not isinstance(scores, list) or not scores:
        raise Invalid("Provide at least one score")
    saved, seen = [], set()
    for item in scores:
        if not isinstance(item, dict) or set(item) != {"term", "score", "reason"}:
            raise Invalid("Use the exact score fields: term, score, reason")
        term = required(item["term"], "Term", MAX_TERM)
        if term.casefold() not in wanted:
            raise Invalid("Scored a term that is not in the inventory")
        if term.casefold() in seen:
            raise Invalid("Score each term once")
        seen.add(term.casefold())
        if type(item["score"]) is not int or not 1 <= item["score"] <= 10:
            raise Invalid("Every score is a whole number from 1 to 10")
        saved.append(
            {
                "term": term,
                "score": item["score"],
                "reason": required(item["reason"], "Score reason", 500),
                "model": model.strip(),
                "scored_at": scored_at,
            }
        )
    saved.sort(key=lambda item: item["term"].casefold())
    report = {
        "schema": SCORING_SCHEMA,
        "model": model.strip(),
        "scored_at": scored_at,
        "scores": saved,
        "boundaries": [
            "Scores are the operating agent's judgement against the app's stored goal, not a measurement.",
            "Each score keeps its reason and model so a negative can be defended weeks later.",
        ],
    }
    return {**report, "sha256": digest(report)}


def candidates(inv: dict, scoring: dict, policy: dict) -> dict:
    """Split inventory rows into flagged candidates and the reasons others were left alone."""
    policy = _policy(policy)
    if not isinstance(inv, dict) or inv.get("schema") != INVENTORY_SCHEMA:
        raise Invalid("Provide a saved paid query inventory")
    if inv["currency"] != policy["currency"]:
        raise Invalid("The policy currency does not match the inventory")
    if not isinstance(scoring, dict) or scoring.get("schema") != SCORING_SCHEMA:
        raise Invalid("Provide a saved scoring record")
    scored = {item["term"].casefold(): item for item in scoring["scores"]}
    flagged, left = [], []
    for row in inv["rows"]:
        term = row["term"].casefold()
        reasons = []
        if not row["mature"]:
            reasons.append("WINDOW_TOO_SHORT")
        if row["conversions"] > 0:
            reasons.append("PROTECTED_CONVERSION")
        score = scored.get(term)
        if score is None:
            reasons.append("UNSCORED")
        if reasons:
            left.append(
                {
                    "term": row["term"],
                    "campaign": row["campaign"],
                    "ad_group": row["ad_group"],
                    "spend_minor": row["spend_minor"],
                    "conversions": row["conversions"],
                    "score": score["score"] if score else None,
                    "left_alone_because": reasons,
                }
            )
            continue
        if score is None:
            raise Invalid("A scored term lost its score record")
        pattern = next((item for item in policy["stop_patterns"] if item in term), None)
        below = score["score"] < policy["threshold"]
        if not (below or pattern):
            left.append(
                {
                    "term": row["term"],
                    "campaign": row["campaign"],
                    "ad_group": row["ad_group"],
                    "spend_minor": row["spend_minor"],
                    "conversions": row["conversions"],
                    "score": score["score"],
                    "left_alone_because": ["ABOVE_THRESHOLD"],
                }
            )
            continue
        if row["spend_minor"] < policy["minimum_spend_minor"]:
            left.append(
                {
                    "term": row["term"],
                    "campaign": row["campaign"],
                    "ad_group": row["ad_group"],
                    "spend_minor": row["spend_minor"],
                    "conversions": row["conversions"],
                    "score": score["score"],
                    "left_alone_because": ["BELOW_MINIMUM_SPEND"],
                }
            )
            continue
        flagged.append(
            {
                "term": row["term"],
                "campaign": row["campaign"],
                "ad_group": row["ad_group"],
                "window_start": row["window_start"],
                "window_end": row["window_end"],
                "spend_minor": row["spend_minor"],
                "clicks": row["clicks"],
                "impressions": row["impressions"],
                "conversions": 0,
                "score": score["score"],
                "score_reason": score["reason"],
                "flag": "STOP_PATTERN" if pattern and not below else "BELOW_THRESHOLD",
                "stop_pattern": pattern,
                "row_sha256": row["row_sha256"],
            }
        )
    flagged.sort(key=lambda item: (-item["spend_minor"], item["term"].casefold()))

    def left_count(reason):
        return sum(1 for row in left if reason in row["left_alone_because"])

    counts = {
        "rows": len(inv["rows"]),
        "flagged": len(flagged),
        "left_alone": len(left),
        "unscored": left_count("UNSCORED"),
        "protected_conversion": left_count("PROTECTED_CONVERSION"),
        "window_too_short": left_count("WINDOW_TOO_SHORT"),
        "above_threshold": left_count("ABOVE_THRESHOLD"),
        "below_minimum_spend": left_count("BELOW_MINIMUM_SPEND"),
    }
    report = {
        "schema": "wmm.pre-spend.candidates.v1",
        "app_id": inv["app_id"],
        "currency": inv["currency"],
        "threshold": policy["threshold"],
        "stop_patterns": policy["stop_patterns"],
        "inventory_sha256": inv["sha256"],
        "scoring_sha256": scoring["sha256"],
        "candidates": flagged,
        "left_alone": left,
        "counts": counts,
        "spend_at_risk_minor": sum(item["spend_minor"] for item in flagged),
        "observed_spend_minor": inv["totals"]["spend_minor"],
    }
    return {**report, "sha256": digest(report)}


def waste_card(result: dict, *, expiry: str, destinations: dict) -> dict:
    """Build the one card the owner approves: terms, destinations, money and expiry."""
    if not isinstance(result, dict) or result.get("schema") != "wmm.pre-spend.candidates.v1":
        raise Invalid("Provide a saved candidate result")
    iso_time(expiry)
    if not result["candidates"]:
        raise Invalid("Nothing is flagged, so there is no card to approve")
    if not isinstance(destinations, dict) or not destinations:
        raise Invalid("Name the destination each campaign's negatives go to")
    for campaign in {item["campaign"] for item in result["candidates"]}:
        if campaign not in destinations:
            raise Invalid("Every flagged campaign needs a named destination")
    groups = {}
    for item in result["candidates"]:
        entry = groups.setdefault(
            (item["campaign"], item["ad_group"]),
            {
                "campaign": item["campaign"],
                "ad_group": item["ad_group"],
                "destination": destinations[item["campaign"]],
                "terms": [],
                "spend_minor": 0,
            },
        )
        entry["terms"].append(
            {"term": item["term"], "match_type": "EXACT", "score": item["score"], "flag": item["flag"]}
        )
        entry["spend_minor"] += item["spend_minor"]
    for entry in groups.values():
        entry["terms"].sort(key=lambda item: item["term"].casefold())
    card = {
        "schema": CARD_SCHEMA,
        "app_id": result["app_id"],
        "expires_at": expiry,
        "cost": {
            "currency": result["currency"],
            "spend_at_risk_minor": result["spend_at_risk_minor"],
            "observed_spend_minor": result["observed_spend_minor"],
            "basis": "OBSERVED_WINDOW_SPEND",
            "note": "What the flagged terms already cost in their windows; not a forecast and not a charge.",
        },
        "term_count": len(result["candidates"]),
        "groups": sorted(groups.values(), key=lambda item: (item["campaign"], item["ad_group"])),
        "evidence": {"candidates_sha256": result["sha256"], "inventory_sha256": result["inventory_sha256"]},
        "requires": ["OWNER_APPROVAL_OF_THIS_CARD"],
        "boundaries": [
            "Approving this card approves a negative keyword list; it does not spend.",
            "Nothing is applied to Google Ads by WMM; the owner imports the sheet.",
            "Each term keeps its score reason and source row hash.",
        ],
    }
    return {**card, "sha256": digest(card)}


EDITOR_COLUMNS = ("Campaign", "Ad Group", "Keyword", "Match Type", "Status")


def editor_export(card: dict) -> str:
    """Write the approved list in Google Ads Editor's negative keyword column shape."""
    if not isinstance(card, dict) or card.get("schema") != CARD_SCHEMA:
        raise Invalid("Provide a saved waste card")
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(EDITOR_COLUMNS)
    for group in card["groups"]:
        for term in group["terms"]:
            writer.writerow([group["campaign"], group["ad_group"], term["term"], "Negative Exact", "Enabled"])
    return buffer.getvalue()


def facts(result: dict) -> dict:
    """Project a candidate result into rule facts so a pause rule can see real spend."""
    if not isinstance(result, dict) or result.get("schema") != "wmm.pre-spend.candidates.v1":
        raise Invalid("Provide a saved candidate result")
    counts = result["counts"]
    return {
        "pre_spend": {
            "currency": result["currency"],
            "candidate_count": counts["flagged"],
            "spend_at_risk_minor": result["spend_at_risk_minor"],
            "observed_spend_minor": result["observed_spend_minor"],
            "unscored_count": counts["unscored"],
            "protected_conversion_count": counts["protected_conversion"],
            "window_too_short_count": counts["window_too_short"],
            "row_count": counts["rows"],
        }
    }


PAUSE_SCHEMA = "wmm.pre-spend.pause-policy.v1"
PAUSE_COLUMNS = (
    "campaign_id",
    "campaign_name",
    "status",
    "currency",
    "spend_minor",
    "downloads",
    "cost_per_download_minor",
    "conversions",
    "running_days",
)


def pause_policy(value: dict) -> dict:
    keys = {
        "schema",
        "target_cost_per_download_minor",
        "double_multiple",
        "zero_conversion_multiple",
        "minimum_running_days",
    }
    if not isinstance(value, dict) or set(value) != keys or value["schema"] != PAUSE_SCHEMA:
        raise Invalid("Use the exact pause policy fields")
    target = amount(value["target_cost_per_download_minor"], "Target cost per download")
    if target <= 0:
        raise Invalid("A target cost per download above zero is required to compare spend")
    for name, low, high in (("double_multiple", 2, 10), ("zero_conversion_multiple", 2, 20)):
        if type(value[name]) is not int or not low <= value[name] <= high:
            raise Invalid("Use a whole multiple from " + str(low) + " to " + str(high))
    if type(value["minimum_running_days"]) is not int or not 1 <= value["minimum_running_days"] <= 90:
        raise Invalid("Use a minimum running window of 1-90 days")
    if value["zero_conversion_multiple"] < value["double_multiple"]:
        raise Invalid("The zero-conversion multiple cannot be lower than the first multiple")
    return {name: value[name] for name in keys}


def _pause_row(value):
    if not isinstance(value, dict) or set(value) != set(PAUSE_COLUMNS):
        raise Invalid("Use the exact campaign cost row fields")
    row = {name: value[name] for name in PAUSE_COLUMNS}
    for name in ("campaign_id", "campaign_name", "status", "currency"):
        row[name] = required(row[name], name.replace("_", " ").title(), MAX_TERM)
    for name in ("spend_minor", "downloads", "conversions", "running_days"):
        if row[name] is not None:
            row[name] = _count(row[name], name.replace("_", " ").title())
    if row["cost_per_download_minor"] is not None:
        row["cost_per_download_minor"] = _count(row["cost_per_download_minor"], "Cost per download")
    return row


def pause_proposals(rows: list[dict], policy: dict, *, observed_at: str) -> dict:
    """Propose a pause for a campaign spending past its target; never pause anything."""
    policy = pause_policy(policy)
    iso_time(observed_at)
    if not isinstance(rows, list) or not rows:
        raise Invalid("Provide at least one campaign cost row")
    if len({row["campaign_id"] for row in (_pause_row(item) for item in rows)}) != len(rows):
        raise Invalid("Each campaign appears once")
    policy_sha = digest(policy)
    target = policy["target_cost_per_download_minor"]
    first = target * policy["double_multiple"]
    second = target * policy["zero_conversion_multiple"]
    proposals, left = [], []
    for item in rows:
        row = _pause_row(item)
        reason = None
        if row["status"] != "ACTIVE":
            reason = "NOT_ACTIVE"
        elif row["conversions"]:
            reason = "PROTECTED_CONVERSION"
        elif row["running_days"] is None or row["running_days"] < policy["minimum_running_days"]:
            reason = "WINDOW_TOO_SHORT"
        elif row["cost_per_download_minor"] is None:
            reason = "MISSING_COST"
        elif row["conversions"] is None:
            reason = "MISSING_CONVERSIONS"
        if reason:
            left.append({"campaign_id": row["campaign_id"], "left_alone_because": [reason]})
            continue
        cost = row["cost_per_download_minor"]
        rule = None
        if cost >= second and not row["conversions"]:
            rule = ("pause.three_x_target_zero_conversions", 950)
        elif cost >= first:
            rule = ("pause.two_x_target", 900)
        if rule is None:
            left.append({"campaign_id": row["campaign_id"], "left_alone_because": ["WITHIN_TARGET"]})
            continue
        multiple = f"{cost / target:.2f}"
        proposals.append(
            {
                "id": digest(["pause", policy_sha, row["campaign_id"], rule[0], cost, row["spend_minor"]]),
                "rule_id": rule[0],
                "priority": rule[1],
                "status": "PROPOSED",
                "action": "Pause campaign",
                "tool": "campaign.pause",
                "reason": "Cost per download is "
                + multiple
                + "x the target after "
                + str(row["running_days"])
                + " days with "
                + ("no confirmed conversion" if not row["conversions"] else "confirmed conversions"),
                "requires": ["OWNER_APPROVAL_OF_THIS_PAUSE"],
                "cooldown": "P1D",
                "campaign": {
                    "id": row["campaign_id"],
                    "name": row["campaign_name"],
                    "status": row["status"],
                },
                "cost": {
                    "currency": row["currency"],
                    "spend_minor": row["spend_minor"],
                    "cost_per_download_minor": cost,
                    "target_cost_per_download_minor": target,
                    "multiple_of_target": multiple,
                    "basis": "PROVIDER_REPORTED_SPEND_AND_DOWNLOADS",
                    "note": (
                        "Spend already incurred in the reported window; a pause stops future spend and refunds nothing."
                    ),
                },
                "fact_snapshot_sha256": digest(row),
                "rule_sha256": policy_sha,
                "observed_at": observed_at,
                "mode": "PROPOSE_ONLY",
            }
        )
    proposals.sort(key=lambda item: (-item["priority"], item["campaign"]["id"]))
    report = {
        "schema": "wmm.pre-spend.pause-proposals.v1",
        "policy_sha256": policy_sha,
        "observed_at": observed_at,
        "proposals": proposals,
        "left_alone": left,
        "boundaries": [
            "Proposals only; nothing is paused and no provider is called.",
            "A converting campaign is never proposed for a spend pause.",
            "Spend already incurred is not recovered by a pause.",
        ],
    }
    return {**report, "sha256": digest(report)}
