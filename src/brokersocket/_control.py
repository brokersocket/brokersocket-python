"""Paths and query strings for the Trade copier, webhook, rules, journal and hosted EA calls, shared
by both clients."""

from __future__ import annotations

import math
from typing import Literal, TypeAlias

from ._core import segment

COPIERS = "/v1/copiers"
WEBHOOKS = "/v1/webhooks"
RULES = "/v1/rules"
JOURNAL = "/v1/journal"
HOSTED_EAS = "/v1/ea/accounts"
EA_COMPILE_URL = "/v1/ea/compile-url"

# A copier, rules or hosted EA call's attempt timeout when neither the call nor the client sets
# one. The gateway waits up to 90 seconds for those services (one engine change can take 60), so
# the default 40 would give up on answers that are coming. It gives journal calls 30.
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
JournalSide: TypeAlias = Literal["long", "short"]
JournalOutcome: TypeAlias = Literal["win", "loss", "breakeven", "open"]
JournalReview: TypeAlias = Literal["reviewed", "unreviewed"]
EaLogKind: TypeAlias = Literal["experts", "journal"]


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


def journal_trade_path(trade_id: str) -> str:
    return f"{JOURNAL}/trades/{id_segment('trade', trade_id)}"


def journal_day_path(date: str) -> str:
    return f"{JOURNAL}/days/{path_segment('date', date)}"


def hosted_ea_path(account: str, rest: str = "") -> str:
    return f"{HOSTED_EAS}/{id_segment('hosted account', account)}{rest}"


def ea_file_path(account: str, file: str, rest: str = "") -> str:
    return hosted_ea_path(account, f"/files/{id_segment('file', file)}{rest}")


def ea_chart_path(account: str, chart: str) -> str:
    return hosted_ea_path(account, f"/charts/{id_segment('chart', chart)}")


def ea_logs_path(account: str, kind: str) -> str:
    return hosted_ea_path(account, f"/logs/{path_segment('log kind', kind)}")


def id_segment(name: str, value: str) -> str:
    return path_segment(f"{name} id", value)


def path_segment(name: str, value: str) -> str:
    """An id or other value for a path, escaped like any other segment. "." and ".." are refused:
    escaping leaves them as they are, and URL handling would read them as "this" and "up one", so
    `remove_follower(copier, "..")` could otherwise send DELETE for the copier itself."""
    if not isinstance(value, str) or not value:  # pyright: ignore[reportUnnecessaryIsInstance]
        raise ValueError(f"A {name} is required, not {value!r}.")
    if value in (".", ".."):
        raise ValueError(f"A {name} can't be {value!r}.")
    return segment(value)


def ea_logs_query(
    since_ms: int | None,
    current_run: bool | None,
    chart: str | None,
    problems_only: bool | None,
    limit: int | None,
) -> Query:
    return query(
        since_ms=since_ms,
        current_run=flag("current_run", current_run),
        chart=chart,
        problems_only=flag("problems_only", problems_only),
        limit=limit,
    )


def flag(name: str, value: bool | None) -> str | None:
    """A true or false for a query string."""
    if value is None:
        return None
    if not isinstance(value, bool):  # pyright: ignore[reportUnnecessaryIsInstance]
        raise ValueError(f"{name} is True or False, not {value!r}.")
    return "true" if value else "false"


def data_file_query(path: str) -> Query:
    if not isinstance(path, str) or not path:  # pyright: ignore[reportUnnecessaryIsInstance]
        raise ValueError(f"A data file's path is required, not {path!r}.")
    return query(path=path)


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
