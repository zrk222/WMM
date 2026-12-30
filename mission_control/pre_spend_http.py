"""Owner-scoped Pre-Spend Guard routes over the local runtime."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, cast

from .common import Invalid

if TYPE_CHECKING:
    from .server import Handler

ACTIONS = ("inventories", "scores", "cards")


def _owner(handler: Handler) -> tuple[str, Callable[[], None]]:
    user, recheck = handler.automation_owner_session()
    return user["principal"], cast(Callable[[], None], recheck)


def get(handler: Handler, app_id: str, route: list[str]) -> None:
    """List the artifacts this owner can build a card from."""
    from .pre_spend_surface import saved

    if route not in ([], ["saved"]):
        raise KeyError("Unknown Pre-Spend Guard route")
    handler.exact_query("Use the exact Pre-Spend Guard address")
    owner, recheck = _owner(handler)
    result = saved(handler.server.service.store, app_id, owner)
    recheck()
    return handler.send(200, result)


def post(handler: Handler, parts: list[str], data: object) -> None:
    """Save an inventory, save a scoring, or build a card; nothing spends."""
    from .pre_spend_surface import card, score, upload

    if len(parts) != 5 or parts[4] not in ACTIONS:
        raise Invalid("Use the exact Pre-Spend Guard address")
    handler.exact_query("Use the exact Pre-Spend Guard address")
    owner, recheck = _owner(handler)
    store = handler.server.service.store
    routes = {
        "inventories": lambda: upload(store, parts[2], owner, data),
        "scores": lambda: score(store, parts[2], owner, data),
        "cards": lambda: card(store, parts[2], owner, data),
    }
    result = routes[parts[4]]()
    recheck()
    return handler.send(201, result)
