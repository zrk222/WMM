"""Pre-Spend Guard routes over a stub handler: exact addresses, owner only, no effects."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import cast

from mission_control.common import Invalid
from mission_control.pre_spend_http import get, post
from mission_control.review_access import Access
from mission_control.server import Handler
from mission_control.store import Store

OWNER = {"principal": "github:987654", "login": "synthetic-owner"}
HEADER = "term,campaign,ad_group,window_start,window_end,impressions,clicks,spend_minor,conversions\n"
EXPORT = HEADER + "journal app,Brand Search,Core,2026-12-06T00:00:00+00:00,2026-12-20T00:00:00+00:00,1000,40,900,0\n"


class Stub:
    def __init__(self, store: Store, principal: str) -> None:
        self.path = "/api/apps/sample-one/pre-spend/inventories"
        self.server = SimpleNamespace(service=SimpleNamespace(store=store))
        self.principal = principal
        self.sent = []
        self.rechecked = 0

    def automation_owner_session(self) -> tuple[dict, object]:
        def recheck():
            self.rechecked += 1

        return {"principal": self.principal}, recheck

    def exact_query(self, message: str) -> None:
        if "?" in self.path:
            raise Invalid(message)

    def send(self, status: int, body: object) -> object:
        self.sent.append((status, body))
        return body


class RouteTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "source/state.sqlite")
        self.store.app("sample-one")
        Access(self.store).bootstrap("sample-one", OWNER, {"confirm_owner": True})

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def body(self) -> dict:
        return {
            "export_text": EXPORT,
            "source": "GOOGLE_ADS_SEARCH_TERMS",
            "currency": "USD",
            "minimum_window_days": 7,
        }

    def test_owner_saves_an_inventory(self) -> None:
        handler = Stub(self.store, OWNER["principal"])
        post(cast(Handler, handler), ["api", "apps", "sample-one", "pre-spend", "inventories"], self.body())
        assert handler.sent[0][0] == 201
        assert handler.sent[0][1]["totals"]["rows"] == 1
        assert handler.rechecked == 1

    def test_unknown_action_is_refused(self) -> None:
        handler = Stub(self.store, OWNER["principal"])
        with self.assertRaises(Invalid):
            post(cast(Handler, handler), ["api", "apps", "sample-one", "pre-spend", "everything"], self.body())

    def test_a_query_string_is_refused(self) -> None:
        handler = Stub(self.store, OWNER["principal"])
        handler.path += "?x=1"
        with self.assertRaises(Invalid):
            post(cast(Handler, handler), ["api", "apps", "sample-one", "pre-spend", "inventories"], self.body())

    def test_a_stranger_is_refused(self) -> None:
        handler = Stub(self.store, "github:111111")
        with self.assertRaises(PermissionError):
            post(cast(Handler, handler), ["api", "apps", "sample-one", "pre-spend", "inventories"], self.body())

    def test_get_lists_what_the_owner_has(self) -> None:
        handler = Stub(self.store, OWNER["principal"])
        get(cast(Handler, handler), "sample-one", ["saved"])
        assert handler.sent[0][0] == 200
        assert handler.sent[0][1]["inventories"] == []

    def test_get_refuses_another_route(self) -> None:
        handler = Stub(self.store, OWNER["principal"])
        with self.assertRaises(KeyError):
            get(cast(Handler, handler), "sample-one", ["everything"])


if __name__ == "__main__":
    unittest.main()
