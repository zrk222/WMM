"""The Google Ads read path: one fixed query, minor-unit money, and no mutation call."""

import json
import unittest
from pathlib import Path
from typing import Any, cast
from unittest.mock import patch

from mission_control.common import Invalid
from mission_control.google_ads_read import AdsReadError, credential, search_terms, window
from mission_control.pre_spend import parse_export

ROOT = Path(__file__).resolve().parents[1]
SAVED = {
    "client_id": "client-id-value",
    "client_secret": "client-secret-value",
    "refresh_token": "refresh-token-value",
    "customer_id": "123-456-7890",
}
ACCOUNT = {"results": [{"customer": {"currencyCode": "USD", "timeZone": "America/New_York"}}]}
TERMS = {
    "results": [
        {
            "searchTermView": {"searchTerm": "free journal app"},
            "campaign": {"name": "Brand Search"},
            "adGroup": {"name": "Core"},
            "metrics": {"impressions": "1000", "clicks": "40", "costMicros": "9000000", "conversions": 0.0},
        },
        {
            "searchTermView": {"searchTerm": 'planner, "2027"'},
            "campaign": {"name": "Category"},
            "adGroup": {"name": "Planning"},
            "metrics": {"impressions": "50", "clicks": "2", "costMicros": "15500", "conversions": 1.0},
        },
        {
            "searchTermView": {"searchTerm": "half a conversion"},
            "campaign": {"name": "Category"},
            "adGroup": {"name": "Planning"},
            "metrics": {"impressions": "10", "clicks": "1", "costMicros": "9900", "conversions": 0.4},
        },
    ]
}


class ReadTest(unittest.TestCase):
    def setUp(self) -> None:
        self.calls = []
        token = {"access_token": "short-lived-token"}

        def fake_post(url, headers, body):
            self.calls.append({"url": url, "headers": headers, "body": body})
            if url.endswith("/token"):
                return token
            if body["query"].startswith("SELECT customer."):
                return ACCOUNT
            return TERMS

        self.post = patch("mission_control.google_ads_read._post", side_effect=fake_post)
        self.post.start()
        self.addCleanup(self.post.stop)

    def read(self) -> dict:
        return search_terms(SAVED, reporting={"start": "2026-12-06", "end": "2026-12-20"})

    def test_credential_accepts_exact_fields_and_normalizes_the_customer_id(self) -> None:
        saved = credential(SAVED)
        self.assertEqual(saved["customer_id"], "1234567890")
        with self.assertRaisesRegex(Invalid, "exact Google Ads credential fields"):
            credential({**SAVED, "password": "unused"})
        with self.assertRaisesRegex(Invalid, "ten-digit"):
            credential({**SAVED, "customer_id": "12345"})
        with self.assertRaisesRegex(Invalid, "Refresh Token"):
            credential({**SAVED, "refresh_token": "  "})

    def test_window_is_bounded_and_ordered(self) -> None:
        self.assertEqual(window({"start": "2026-12-06", "end": "2026-12-20"})[0].isoformat(), "2026-12-06")
        with self.assertRaisesRegex(Invalid, "end after it starts"):
            window({"start": "2026-12-20", "end": "2026-12-20"})
        with self.assertRaisesRegex(Invalid, "at most 90 days"):
            window({"start": "2026-01-01", "end": "2026-12-20"})
        with self.assertRaisesRegex(Invalid, "YYYY-MM-DD"):
            window({"start": "December 6", "end": "2026-12-20"})

    def test_the_read_exchanges_the_refresh_token_and_asks_one_fixed_query(self) -> None:
        self.read()
        token_call, account_call, terms_call = self.calls
        self.assertEqual(token_call["url"], "https://oauth2.googleapis.com/token")
        self.assertEqual(token_call["body"]["grant_type"], "refresh_token")
        self.assertNotIn("scope", token_call["body"])
        for call in (account_call, terms_call):
            self.assertTrue(call["url"].startswith("https://googleads.googleapis.com/v26/customers/1234567890/"))
            self.assertEqual(call["headers"], {"Authorization": "Bearer short-lived-token"})
        self.assertIn("segments.date BETWEEN '2026-12-06' AND '2026-12-20'", terms_call["body"]["query"])

    def test_money_arrives_in_minor_units_and_the_window_carries_the_account_zone(self) -> None:
        result = self.read()
        rows = result["rows"]
        self.assertEqual([row["spend_minor"] for row in rows], [900, 1, 0])
        self.assertEqual(rows[0]["window_start"], "2026-12-06T00:00:00-05:00")
        self.assertEqual(rows[0]["window_end"], "2026-12-21T00:00:00-05:00")
        self.assertEqual(result["account"]["currency"], "USD")

    def test_a_fraction_of_a_conversion_still_protects_its_term(self) -> None:
        rows = self.read()["rows"]
        self.assertEqual([row["conversions"] for row in rows], [0, 1, 1])

    def test_the_export_round_trips_through_the_inventory_parser(self) -> None:
        result = self.read()
        parsed = parse_export(result["export_text"])
        self.assertEqual(len(parsed), 3)
        self.assertEqual(parsed[1]["term"], 'planner, "2027"')
        self.assertEqual(parsed[0]["spend_minor"], 900)
        self.assertEqual(result["sha256"], __import__("hashlib").sha256(result["export_text"].encode()).hexdigest())

    def rows_for(self, terms: list) -> object:
        """Answer the account read and the terms read separately, as the real calls do."""

        def answer(saved, token, query):
            if query.startswith("SELECT customer."):
                return [{"customer": ACCOUNT["results"][0]["customer"]}]
            return terms

        return patch("mission_control.google_ads_read._call", side_effect=answer)

    def test_an_unreadable_provider_row_is_refused_rather_than_zeroed(self) -> None:
        broken = [{"searchTermView": {"searchTerm": "term"}, "metrics": {"costMicros": "9.5"}}]
        with cast(Any, self.rows_for(broken)), self.assertRaises(AdsReadError):
            self.read()

    def test_a_second_page_is_refused_rather_than_truncated(self) -> None:
        with (
            patch(
                "mission_control.google_ads_read._post",
                side_effect=[
                    {"access_token": "short-lived-token"},
                    ACCOUNT,
                    {"results": TERMS["results"], "nextPageToken": "more"},
                ],
            ),
            self.assertRaisesRegex(AdsReadError, "narrow it"),
        ):
            self.read()

    def test_the_module_has_no_mutation_call_to_reach(self) -> None:
        source = (ROOT / "mission_control/google_ads_read.py").read_text(encoding="utf-8")
        body = source.split('"""', 2)[2]
        self.assertNotIn("mutate", body.lower())
        self.assertEqual(body.count("https://"), 3)
        for endpoint in ("googleads.googleapis.com", "oauth2.googleapis.com"):
            self.assertIn(endpoint, body)
        self.assertEqual(json.loads(json.dumps(SAVED))["customer_id"], "123-456-7890")


if __name__ == "__main__":
    unittest.main()
