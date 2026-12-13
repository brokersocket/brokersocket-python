"""TradeRequest: a recorded trade request, as a trade call or a lookup gives it."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, cast

from .errors import TradeNotAccepted
from .types import Realised, RequestView, SentRequest

__all__ = ["ACCEPTED_STATES", "FINAL_STATES", "OUTSTANDING_STATES", "TradeRequest"]

# MT5 took the request (not necessarily a fill: see TradeRequest).
ACCEPTED_STATES = frozenset({"completed", "placed", "partial"})
# Nothing more happens to the request.
FINAL_STATES = ACCEPTED_STATES | {"rejected", "not_sent", "not_executed", "executed"}
# No outcome yet: it may still execute.
OUTSTANDING_STATES = frozenset({"pending", "unknown"})
# `result` is MT5's own answer (a TradeResult) in these states.
_TRADE_SERVER_ANSWERED = ACCEPTED_STATES | {"rejected"}
# raise_for_state() raises for these.
_NOT_ACCEPTED = frozenset({"rejected", "not_sent", "not_executed"})


class TradeRequest:
    """A recorded trade request. The wire body is kept untouched in `raw`.

    `state` is the API's string as it came: one of the nine known states, or anything a newer
    API sends (treated as neither accepted nor final). `result` depends on the state:

    - completed, placed, partial, rejected: the trade server's answer (`retcode`,
      `retcode_name`, `order`, `deal` and the rest). On an MT4 account `retcode` is the MT5 code
      MT4's error maps to, and `mt4_error`, `mt4_error_text` and `remainder_ticket` are added.
      On a cTrader account it is the MT5 code cTrader's error maps to, with `ctrader_error` and
      `ctrader_error_text`, and pending order, modify and stops results carry the levels set
    - not_sent: the terminal's refusal, `{error, message}`
    - not_executed: the refusal when `settlement` is "evidence"; who settled it and why when it
      is "operator"
    - executed: who settled it and why, `{outcome, settled_by, reason}`
    - pending, unknown: None

    `completed` means MT5 completed the request, whatever it was: a market order filled, but
    also a pending order placed, an order modified or cancelled, stops set. A fill shows as a
    deal: `result["deal"]` is non-zero (and `sent["action"]` is "deal"). A placed pending order
    has `result["order"]` set and `result["deal"]` 0.

    `realised` is what the request realised, from the broker's closing deals: None when the
    request is known to have closed nothing (an order that only opened or added, a rejection,
    any request but a close, a close by or a netting order). Its `status` is:

    - "known": every closing deal is known, and `profit`, `commission`, `swap` and `fee` are
      their totals in `currency`
    - "pending": no answer yet, or the broker has not reported all of the deals yet
    - "unknown": its deals can't be told apart until the request's order is on record

    Only "known" carries amounts (`"profit" in realised` tells a type checker so). While it is
    "pending" or "unknown", look the request up again later for the totals. It shows the
    request as it stood when the answer was made.

    `idempotency_key` is set only on the answer to a trade call this client made, and
    `http_status` only on answers from the REST API.
    """

    __slots__ = (
        "error",
        "http_status",
        "id",
        "idempotency_key",
        "message",
        "raw",
        "realised",
        "result",
        "sent",
        "settlement",
        "state",
    )

    id: str
    state: str
    sent: SentRequest
    result: Any
    realised: Realised | None
    message: str
    error: str | None
    settlement: str | None
    idempotency_key: str | None
    http_status: int | None
    raw: RequestView

    def __init__(
        self,
        body: RequestView,
        *,
        http_status: int | None = None,
        idempotency_key: str | None = None,
    ) -> None:
        if not is_recorded_request(body):
            raise ValueError("Not a recorded request: it needs a string `request` and `state`.")
        self.raw = body
        self.id = body["request"]
        self.state = body["state"]
        self.sent = body.get("sent", cast(SentRequest, {}))
        self.result = body.get("result")
        self.realised = body.get("realised")
        self.message = body.get("message", "")
        self.error = body.get("error")
        self.settlement = body.get("settlement")
        self.idempotency_key = idempotency_key
        self.http_status = http_status

    @property
    def accepted(self) -> bool:
        """MT5 took the request: completed, placed or partial. Not the same as filled: a fill
        has a non-zero `result["deal"]`."""
        return self.state in ACCEPTED_STATES

    @property
    def final(self) -> bool:
        """Nothing more happens to it. False for a state this SDK doesn't know."""
        return self.state in FINAL_STATES

    @property
    def outstanding(self) -> bool:
        """No outcome yet (pending or unknown): it may still execute."""
        return self.state in OUTSTANDING_STATES

    @property
    def retcode(self) -> int | None:
        """MT5's retcode, when `result` is MT5's answer."""
        value = self._trade_result().get("retcode")
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    @property
    def retcode_name(self) -> str | None:
        """The retcode's name, such as TRADE_RETCODE_DONE, when `result` is MT5's answer."""
        value = self._trade_result().get("retcode_name")
        return value if isinstance(value, str) else None

    def raise_for_state(self) -> TradeRequest:
        """Raise TradeNotAccepted if the request is rejected, not_sent or not_executed.

        Returns the request otherwise, pending and unknown included: those may still execute.
        """
        if self.state in _NOT_ACCEPTED:
            raise TradeNotAccepted(self)
        return self

    def _trade_result(self) -> Mapping[str, Any]:
        result: object = self.result
        if self.state in _TRADE_SERVER_ANSWERED and isinstance(result, Mapping):
            return cast(Mapping[str, Any], result)
        return {}

    def __repr__(self) -> str:
        return f"TradeRequest(id={self.id!r}, state={self.state!r})"


def is_recorded_request(body: object) -> bool:
    """The one check made on a body: a JSON object with a string `request` and `state`."""
    if not isinstance(body, Mapping):
        return False
    fields = cast(Mapping[str, object], body)
    return isinstance(fields.get("request"), str) and isinstance(fields.get("state"), str)
