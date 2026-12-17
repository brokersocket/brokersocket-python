"""The messages a price stream yields, from `account(id).prices.stream()`.

Each is a plain dict with the fields the stream sends, told apart by `type`. Nothing is checked
at run time, so a field or message type a newer API adds is passed through as it is. See
https://docs.brokersocket.com/price-streaming for the stream itself.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, TypeAlias, TypedDict

if TYPE_CHECKING:
    from typing_extensions import NotRequired

__all__ = [
    "ConnectedEvent",
    "ErrorEvent",
    "PriceEvent",
    "StatusEvent",
    "SubscribedEvent",
    "TickEvent",
]


class ConnectedEvent(TypedDict):
    """The first message on every stream, a reconnected one included.

    `connected` says whether the account is connected to the broker now. `subscribed` are the
    symbols asked for that the broker knows and the stream watches, `pending` those the broker
    hasn't confirmed yet (a `subscribed` message follows when it has), and `unknown` names the
    broker doesn't have, which aren't watched.
    """

    type: Literal["connected"]
    account: str
    connected: bool
    max_symbols: int
    subscribed: list[str]
    pending: list[str]
    unknown: list[str]


class SubscribedEvent(TypedDict):
    """The stream's whole set after a change: the answer to `subscribe`, `unsubscribe` and
    `set`, and sent unasked when pending symbols are confirmed or the account's broker changes."""

    type: Literal["subscribed"]
    symbols: list[str]
    pending: list[str]
    unknown: list[str]


class TickEvent(TypedDict):
    """A symbol's new price, with the tick call's fields. `time_msc` is the tick's time in
    milliseconds since 1970 by the broker's server clock. At most one comes every 50 ms for a
    symbol: the latest price is sent and those in between skipped."""

    type: Literal["tick"]
    symbol: str
    bid: float
    ask: float
    last: float
    volume: float
    flags: int
    time_msc: int


class StatusEvent(TypedDict):
    """The account's connection to the broker changed. `reason` is the account's status (such
    as "disconnected"), left out when `connected` is True. Ticks stop until it reconnects."""

    type: Literal["status"]
    connected: bool
    reason: NotRequired[str]


class ErrorEvent(TypedDict):
    """A change was refused, and the stream stays open: `code` is "invalid_message",
    "too_many_symbols" or "rate_limited" (send it again a second later). Check `code`, not
    `message`."""

    type: Literal["error"]
    code: str
    message: str


PriceEvent: TypeAlias = ConnectedEvent | SubscribedEvent | TickEvent | StatusEvent | ErrorEvent
