"""Paths and query strings for the Trade copier, webhook and rules calls, shared by both clients."""

from __future__ import annotations

import math
from typing import Literal, TypeAlias

from ._core import segment

COPIERS = "/v1/copiers"
WEBHOOKS = "/v1/webhooks"
RULES = "/v1/rules"

# A copier or rules call's attempt timeout when neither the call nor the client sets one. The
# gateway waits up to 90 seconds for the copier and rules services (one engine change can take
# 60), so the default 40 would give up on answers that are coming.
CONTROL_TIMEOUT = 95.0

Query: TypeAlias = tuple[tuple[str, str], ...]

# Query values the API takes, closed like the other request enums.
SizingMode: TypeAlias = Literal["balance_ratio", "equity_ratio", "multiplier", "fixed", "risk_pct"]
TraceCode: TypeAlias = Literal[
    "copied",
    "max_lots",
    "stale_price",
    "stale_age",
    "unmapped_symbol",
    "kill_switch",
    "conflict",
    "follower_unreachable",
    "billing_hold",
    "spec_drift",
    "paused",
    "equity_protector",
    "below_min_lot",
    "sizing_refused",
    "broker_rejected",
    "unknown_outcome",
    "not_copied_existing",
]
TraceResult: TypeAlias = Literal["filled", "skipped", "failed", "pending"]
DeliveryStatus: TypeAlias = Literal["pending", "retrying", "delivered", "failed"]
RuleScope: TypeAlias = Literal["position", "account"]
RuleQueryStatus: TypeAlias = Literal[
    "active", "dry_run", "paused", "locked", "attention", "pending", "suspended"
]
RuleOutcome: TypeAlias = Literal[
    "applied",
    "filled",
    "partial",
    "dry_run",
    "skipped",
    "failed",
    "locked",
    "unlocked",
    "warning",
    "attention",
    "recovered",
]


def copier_path(copier_id: str, rest: str = "") -> str:
    return f"{COPIERS}/{id_segment('copier', copier_id)}{rest}"


def follower_path(copier_id: str, follower_id: str, rest: str = "") -> str:
    follower = id_segment("follower", follower_id)
    return copier_path(copier_id, f"/followers/{follower}{rest}")


def webhook_path(webhook_id: str, rest: str = "") -> str:
    return f"{WEBHOOKS}/{id_segment('webhook', webhook_id)}{rest}"


def delivery_path(webhook_id: str, delivery_id: str, rest: str = "") -> str:
    delivery = id_segment("delivery", delivery_id)
    return webhook_path(webhook_id, f"/deliveries/{delivery}{rest}")


def rule_path(rule_id: str, rest: str = "") -> str:
    return f"{RULES}/{id_segment('rule', rule_id)}{rest}"


def id_segment(name: str, value: str) -> str:
    """An id for a path, escaped like any other segment. "." and ".." are refused: escaping
    leaves them as they are, and URL handling would read them as "this" and "up one", so
    `remove_follower(copier, "..")` could otherwise send DELETE for the copier itself."""
    if not isinstance(value, str) or not value:  # pyright: ignore[reportUnnecessaryIsInstance]
        raise ValueError(f"A {name} id is required, not {value!r}.")
    if value in (".", ".."):
        raise ValueError(f"A {name} id can't be {value!r}.")
    return segment(value)


def query(**values: str | float | None) -> Query:
    """A query string from keyword arguments, in the order given, leaving out those left None."""
    pairs: list[tuple[str, str]] = []
    for name, value in values.items():
        if value is None:
            continue
        if isinstance(value, bool) or (isinstance(value, float) and not math.isfinite(value)):
            raise ValueError(f"{name} is a number or a string, not {value!r}.")
        pairs.append((name, value if isinstance(value, str) else str(value)))
    return tuple(pairs)
