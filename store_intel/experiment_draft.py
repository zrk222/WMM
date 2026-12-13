"""Draft (never register) a WMM experiment.register body for a reviewed proposal.

WMM's register operation accepts only activation_rate, paid_conversion or
retention_rate as primary_metric. App Store search position is NOT one of them,
so it is tracked as a separate follow-up observation (a later MARKET_RESEARCH
packet), never as the experiment's primary metric. Owner-only values are left
as REQUIRED_FROM_OWNER and the draft is marked not ready until they are filled.
"""

ALLOWED_METRICS = ("activation_rate", "paid_conversion", "retention_rate")
REQUIRED = "REQUIRED_FROM_OWNER"
OWNER_FIELDS = (
    "owner",
    "baseline_rate",
    "minimum_detectable_effect",
    "treatment_allocation",
    "analysis_at",
    "assignment_method",
    "assignment_source",
    "guardrails",
    "control",
    "treatment",
)


def draft(
    name: str,
    hypothesis: str,
    primary_metric: str,
    stop_rule: str,
    rollback_plan: str,
    tracked_phrases: tuple[str, ...] | list[str] = (),
) -> dict:
    if primary_metric not in ALLOWED_METRICS:
        raise ValueError(
            "primary_metric must be one of %s; search position is a follow-up observation" % ", ".join(ALLOWED_METRICS)
        )
    body = {
        "manifest_version": 1,
        "name": name,
        "hypothesis": hypothesis,
        "primary_metric": primary_metric,
        "stop_rule": stop_rule,
        "rollback_plan": rollback_plan,
    }
    for f in OWNER_FIELDS:
        body[f] = REQUIRED
    missing = [k for k, v in body.items() if v == REQUIRED]
    return {
        "operation": "experiment.register",
        "ready": not missing,
        "missing": missing,
        "input": body,
        "follow_up_observation": {
            "kind": "MARKET_RESEARCH",
            "phrases": list(tracked_phrases),
            "note": "Re-run the SERP packet after the change ships; compare saved snapshots. "
            "Position change is context, not the experiment's result.",
        },
    }
