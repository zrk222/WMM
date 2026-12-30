"""Pre-Spend Guard behavior on synthetic paid query exports only."""

import unittest

from mission_control.common import Invalid
from mission_control.pre_spend import (
    POLICY_SCHEMA,
    candidates,
    editor_export,
    facts,
    inventory,
    parse_export,
    score_terms,
    waste_card,
)

HEADER = "term,campaign,ad_group,window_start,window_end,impressions,clicks,spend_minor,conversions\n"


def row(
    term: str,
    spend: int | str,
    conversions: int = 0,
    days: int = 14,
    campaign: str = "Brand Search",
    ad_group: str = "Core",
) -> str:
    end = "2026-12-20T00:00:00+00:00"
    start = "2026-12-06T00:00:00+00:00" if days == 14 else "2026-12-18T00:00:00+00:00"
    return f"{term},{campaign},{ad_group},{start},{end},1000,40,{spend},{conversions}\n"


def policy(**overrides: object) -> dict:
    value = {
        "schema": POLICY_SCHEMA,
        "currency": "USD",
        "threshold": 5,
        "stop_patterns": ["free", "crack"],
        "minimum_window_days": 7,
        "minimum_spend_minor": 0,
    }
    value.update(overrides)
    return value


def built(text: str, *, minimum_window_days: int = 7) -> dict:
    return inventory(
        parse_export(HEADER + text),
        app_id="sudhi",
        source="GOOGLE_ADS_SEARCH_TERMS",
        currency="USD",
        minimum_window_days=minimum_window_days,
    )


class ParseTest(unittest.TestCase):
    def test_rejects_missing_column(self) -> None:
        with self.assertRaises(Invalid):
            parse_export("term,campaign,ad_group\nx,y,z\n")

    def test_rejects_unparseable_money(self) -> None:
        with self.assertRaises(Invalid):
            parse_export(HEADER + row("decision app", "12.50"))

    def test_rejects_empty_export(self) -> None:
        with self.assertRaises(Invalid):
            parse_export(HEADER)


class InventoryTest(unittest.TestCase):
    def test_totals_and_maturity(self) -> None:
        inv = built(row("decision app", 900) + row("free decision app", 400, days=1))
        assert inv["totals"]["rows"] == 2
        assert inv["totals"]["spend_minor"] == 1300
        assert inv["totals"]["mature_rows"] == 1
        assert {item["term"]: item["mature"] for item in inv["rows"]} == {
            "decision app": True,
            "free decision app": False,
        }

    def test_rejects_duplicate_rows(self) -> None:
        with self.assertRaises(Invalid):
            built(row("decision app", 900) + row("decision app", 900))

    def test_rejects_bad_window(self) -> None:
        text = HEADER + "x,y,z,2026-12-20T00:00:00+00:00,2026-12-06T00:00:00+00:00,1,1,1,0\n"
        with self.assertRaises(Invalid):
            built(text.split("\n", 1)[1])

    def test_rejects_unknown_source(self) -> None:
        with self.assertRaises(Invalid):
            inventory(
                parse_export(HEADER + row("x", 100)),
                app_id="sudhi",
                source="MYSTERY",
                currency="USD",
                minimum_window_days=7,
            )

    def test_hash_is_stable(self) -> None:
        first = built(row("decision app", 900))
        second = built(row("decision app", 900))
        assert first["sha256"] == second["sha256"]


class ScoringTest(unittest.TestCase):
    def test_records_reason_and_model(self) -> None:
        saved = score_terms(
            ["decision app"],
            [{"term": "decision app", "score": 7, "reason": "matches the stored goal"}],
            model="operating-agent",
            scored_at="2026-12-20T09:00:00+00:00",
        )
        assert saved["scores"][0]["score"] == 7
        assert saved["scores"][0]["model"] == "operating-agent"

    def test_refuses_score_without_reason(self) -> None:
        with self.assertRaises(Invalid):
            score_terms(
                ["decision app"],
                [{"term": "decision app", "score": 7, "reason": " "}],
                model="operating-agent",
                scored_at="2026-12-20T09:00:00+00:00",
            )

    def test_refuses_score_out_of_range(self) -> None:
        with self.assertRaises(Invalid):
            score_terms(
                ["decision app"],
                [{"term": "decision app", "score": 11, "reason": "x"}],
                model="operating-agent",
                scored_at="2026-12-20T09:00:00+00:00",
            )

    def test_refuses_term_not_in_inventory(self) -> None:
        with self.assertRaises(Invalid):
            score_terms(
                ["decision app"],
                [{"term": "something else", "score": 3, "reason": "x"}],
                model="operating-agent",
                scored_at="2026-12-20T09:00:00+00:00",
            )


class CandidateTest(unittest.TestCase):
    def score(self, terms: list[str], value: int = 3) -> dict:
        return score_terms(
            terms,
            [{"term": term, "score": value, "reason": "outside the buying criteria"} for term in terms],
            model="operating-agent",
            scored_at="2026-12-20T09:00:00+00:00",
        )

    def test_flags_below_threshold(self) -> None:
        inv = built(row("journal app", 900))
        result = candidates(inv, self.score(["journal app"]), policy())
        assert result["counts"]["flagged"] == 1
        assert result["candidates"][0]["flag"] == "BELOW_THRESHOLD"
        assert result["spend_at_risk_minor"] == 900

    def test_confirmed_conversion_is_never_flagged(self) -> None:
        inv = built(row("journal app", 900, conversions=1))
        result = candidates(inv, self.score(["journal app"]), policy())
        assert result["candidates"] == []
        assert result["left_alone"][0]["left_alone_because"] == ["PROTECTED_CONVERSION"]
        assert result["counts"]["protected_conversion"] == 1

    def test_immature_window_is_never_scored_or_flagged(self) -> None:
        inv = built(row("journal app", 900, days=1))
        result = candidates(inv, self.score(["journal app"]), policy())
        assert result["candidates"] == []
        assert "WINDOW_TOO_SHORT" in result["left_alone"][0]["left_alone_because"]

    def test_unscored_term_is_left_alone_not_zeroed(self) -> None:
        inv = built(row("journal app", 900))
        result = candidates(inv, self.score(["other term"]), policy())
        assert result["candidates"] == []
        assert result["left_alone"][0]["score"] is None
        assert result["counts"]["unscored"] == 1

    def test_stop_pattern_flags_above_threshold_term(self) -> None:
        inv = built(row("free decision app", 900))
        result = candidates(inv, self.score(["free decision app"], value=9), policy())
        assert result["candidates"][0]["flag"] == "STOP_PATTERN"
        assert result["candidates"][0]["stop_pattern"] == "free"

    def test_above_threshold_term_is_left_alone(self) -> None:
        inv = built(row("decision app", 900))
        result = candidates(inv, self.score(["decision app"], value=9), policy())
        assert result["left_alone"][0]["left_alone_because"] == ["ABOVE_THRESHOLD"]

    def test_minimum_spend_leaves_small_term(self) -> None:
        inv = built(row("journal app", 50))
        result = candidates(inv, self.score(["journal app"]), policy(minimum_spend_minor=100))
        assert result["left_alone"][0]["left_alone_because"] == ["BELOW_MINIMUM_SPEND"]

    def test_currency_must_match(self) -> None:
        inv = built(row("journal app", 900))
        with self.assertRaises(Invalid):
            candidates(inv, self.score(["journal app"]), policy(currency="THB"))

    def test_facts_project_spend(self) -> None:
        inv = built(row("journal app", 900))
        result = candidates(inv, self.score(["journal app"]), policy())
        projected = facts(result)["pre_spend"]
        assert projected["candidate_count"] == 1
        assert projected["spend_at_risk_minor"] == 900
        assert projected["observed_spend_minor"] == 900


class CardTest(unittest.TestCase):
    def result(self) -> dict:
        inv = built(row("journal app", 900))
        scoring = score_terms(
            ["journal app"],
            [{"term": "journal app", "score": 2, "reason": "wrong persona"}],
            model="operating-agent",
            scored_at="2026-12-20T09:00:00+00:00",
        )
        return candidates(inv, scoring, policy())

    def test_card_carries_cost_and_expiry(self) -> None:
        card = waste_card(
            self.result(), expiry="2027-01-03T09:00:00+00:00", destinations={"Brand Search": "Brand Search negatives"}
        )
        assert card["cost"]["spend_at_risk_minor"] == 900
        assert card["cost"]["basis"] == "OBSERVED_WINDOW_SPEND"
        assert card["term_count"] == 1
        assert card["groups"][0]["destination"] == "Brand Search negatives"

    def test_expiry_needs_timezone(self) -> None:
        with self.assertRaises(Invalid):
            waste_card(self.result(), expiry="2027-01-03T09:00:00", destinations={"Brand Search": "x"})

    def test_every_flagged_campaign_needs_a_destination(self) -> None:
        with self.assertRaises(Invalid):
            waste_card(self.result(), expiry="2027-01-03T09:00:00+00:00", destinations={"Other": "x"})

    def test_no_card_when_nothing_is_flagged(self) -> None:
        inv = built(row("decision app", 0))
        scoring = score_terms(
            ["decision app"],
            [{"term": "decision app", "score": 9, "reason": "matches the goal"}],
            model="operating-agent",
            scored_at="2026-12-20T09:00:00+00:00",
        )
        result = candidates(inv, scoring, policy())
        with self.assertRaises(Invalid):
            waste_card(result, expiry="2027-01-03T09:00:00+00:00", destinations={"Brand Search": "x"})

    def test_editor_export_shape(self) -> None:
        card = waste_card(
            self.result(), expiry="2027-01-03T09:00:00+00:00", destinations={"Brand Search": "Brand Search negatives"}
        )
        lines = editor_export(card).splitlines()
        assert lines[0] == "Campaign,Ad Group,Keyword,Match Type,Status"
        assert lines[1] == "Brand Search,Core,journal app,Negative Exact,Enabled"


if __name__ == "__main__":
    unittest.main()


class PauseTest(unittest.TestCase):
    def policy(self, **overrides: object) -> dict:
        value = {
            "schema": "wmm.pre-spend.pause-policy.v1",
            "target_cost_per_download_minor": 1000,
            "double_multiple": 2,
            "zero_conversion_multiple": 3,
            "minimum_running_days": 14,
        }
        value.update(overrides)
        return value

    def row(self, **overrides: object) -> dict:
        value = {
            "campaign_id": "camp-1",
            "campaign_name": "Brand Search",
            "status": "ACTIVE",
            "currency": "USD",
            "spend_minor": 90000,
            "downloads": 30,
            "cost_per_download_minor": 3000,
            "conversions": 0,
            "running_days": 20,
        }
        value.update(overrides)
        return value

    def test_three_x_with_zero_conversions_proposes_pause(self) -> None:
        from mission_control.pre_spend import pause_proposals

        result = pause_proposals([self.row()], self.policy(), observed_at="2026-12-20T09:00:00+00:00")
        assert len(result["proposals"]) == 1
        proposal = result["proposals"][0]
        assert proposal["rule_id"] == "pause.three_x_target_zero_conversions"
        assert proposal["tool"] == "campaign.pause"
        assert proposal["cost"]["multiple_of_target"] == "3.00"
        assert proposal["cost"]["basis"] == "PROVIDER_REPORTED_SPEND_AND_DOWNLOADS"
        assert proposal["requires"] == ["OWNER_APPROVAL_OF_THIS_PAUSE"]

    def test_two_x_proposes_pause(self) -> None:
        from mission_control.pre_spend import pause_proposals

        result = pause_proposals(
            [self.row(cost_per_download_minor=2100)], self.policy(), observed_at="2026-12-20T09:00:00+00:00"
        )
        assert result["proposals"][0]["rule_id"] == "pause.two_x_target"

    def test_converting_campaign_is_never_proposed(self) -> None:
        from mission_control.pre_spend import pause_proposals

        result = pause_proposals(
            [self.row(conversions=2, cost_per_download_minor=9000)],
            self.policy(),
            observed_at="2026-12-20T09:00:00+00:00",
        )
        assert result["proposals"] == []
        assert result["left_alone"][0]["left_alone_because"] == ["PROTECTED_CONVERSION"]

    def test_young_campaign_is_left_alone(self) -> None:
        from mission_control.pre_spend import pause_proposals

        result = pause_proposals(
            [self.row(running_days=5, cost_per_download_minor=9000)],
            self.policy(),
            observed_at="2026-12-20T09:00:00+00:00",
        )
        assert result["proposals"] == []
        assert result["left_alone"][0]["left_alone_because"] == ["WINDOW_TOO_SHORT"]

    def test_missing_cost_is_not_treated_as_zero(self) -> None:
        from mission_control.pre_spend import pause_proposals

        result = pause_proposals(
            [self.row(cost_per_download_minor=None)], self.policy(), observed_at="2026-12-20T09:00:00+00:00"
        )
        assert result["proposals"] == []
        assert result["left_alone"][0]["left_alone_because"] == ["MISSING_COST"]

    def test_paused_campaign_is_not_proposed(self) -> None:
        from mission_control.pre_spend import pause_proposals

        result = pause_proposals(
            [self.row(status="PAUSED", cost_per_download_minor=9000)],
            self.policy(),
            observed_at="2026-12-20T09:00:00+00:00",
        )
        assert result["proposals"] == []
        assert result["left_alone"][0]["left_alone_because"] == ["NOT_ACTIVE"]

    def test_identical_facts_keep_the_same_proposal_id(self) -> None:
        from mission_control.pre_spend import pause_proposals

        first = pause_proposals([self.row()], self.policy(), observed_at="2026-12-20T09:00:00+00:00")
        second = pause_proposals([self.row()], self.policy(), observed_at="2026-12-21T09:00:00+00:00")
        assert first["proposals"][0]["id"] == second["proposals"][0]["id"]

    def test_target_must_be_above_zero(self) -> None:
        from mission_control.pre_spend import pause_proposals

        with self.assertRaises(Invalid):
            pause_proposals(
                [self.row()],
                self.policy(target_cost_per_download_minor=0),
                observed_at="2026-12-20T09:00:00+00:00",
            )
