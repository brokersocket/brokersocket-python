"""Paths, queries and idempotency keys for the Partner API, shared by both partner clients."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from ._control import Query, flag, id_segment, query
from ._core import Kind, Spec, control_body, control_change, control_read, new_key
from .types import PartnerAccountStatus, PartnerDeliveryState, PartnerPlatform

PARTNER_KEY_ENV = "BROKERSOCKET_PARTNER_KEY"
PARTNER_BASE_URL = "https://partners.brokersocket.com"

ACCOUNTS = "/v1/accounts"
BROKERS = "/v1/brokers"
CAPACITY = "/v1/capacity"


def partner_account_path(account_id: str, rest: str = "") -> str:
    return f"{ACCOUNTS}/{id_segment('account', account_id)}{rest}"


def brokers_path(platform: PartnerPlatform, rest: str = "") -> str:
    return f"{BROKERS}/{check_platform(platform)}{rest}"


def check_platform(platform: str) -> str:
    if platform not in ("mt5", "mt4"):
        raise ValueError('platform is "mt5" or "mt4".')
    return platform


def accounts_query(
    external_user_id: str | None,
    external_account_id: str | None,
    status: PartnerAccountStatus | None,
    read_only: bool | None,
    limit: int | None,
    cursor: str | None,
) -> Query:
    return query(
        external_user_id=external_user_id,
        external_account_id=external_account_id,
        status=status,
        read_only=flag("read_only", read_only),
        limit=limit,
        cursor=cursor,
    )


def servers_query(q: str | None, limit: int | None) -> Query:
    return query(q=q, limit=limit)


def deliveries_query(
    state: PartnerDeliveryState | None,
    event_type: str | None,
    account_id: str | None,
    limit: int | None,
    cursor: str | None,
) -> Query:
    return query(
        state=state,
        event_type=event_type,
        account_id=account_id,
        limit=limit,
        cursor=cursor,
    )


_PRINTABLE = re.compile(r"[\x21-\x7e](?:[\x20-\x7e]{0,253}[\x21-\x7e])?")


def check_account_key(key: str) -> str:
    """A partner account create's Idempotency-Key: 1 to 255 printable ASCII characters, with no
    space at either end (HTTP would strip one, so the key sent would not be the key kept)."""
    if not isinstance(key, str) or not _PRINTABLE.fullmatch(key):  # pyright: ignore[reportUnnecessaryIsInstance]
        raise ValueError(
            "An idempotency key is 1 to 255 printable ASCII characters, "
            "with no space at either end."
        )
    return key


def partner_read(
    operation: str,
    path: str,
    query: Query = (),
    *,
    method: str = "GET",
    body: Mapping[str, Any] | None = None,
) -> Spec:
    """A Partner API read, including `check_server`, a POST that changes nothing."""
    return control_read(operation, path, query, method=method, body=body, partner=True)


def partner_change(
    operation: str,
    method: str,
    path: str,
    body: Mapping[str, Any] | None = None,
    query: Query = (),
) -> Spec:
    """A Partner API change: sent once and never repeated."""
    return control_change(operation, method, path, body, query, partner=True)


def partner_create(operation: str, body: Mapping[str, Any], idempotency_key: str | None) -> Spec:
    """Connecting a partner account: keyed, and its success answer is plain JSON."""
    key = new_key() if idempotency_key is None else check_account_key(idempotency_key)
    return Spec(
        operation,
        "POST",
        ACCOUNTS,
        Kind.TRADE,
        body=control_body(body),
        idempotency_key=key,
        returns_json=True,
        outcome="account",
        partner=True,
    )
