"""The exceptions the SDK raises.

An exception means there is no recorded request in hand: either nothing was sent, or the
outcome is unknown and `OutcomeUnknown` carries the idempotency key to resolve it with. A trade
that the trade server rejected, or that the terminal did not send, is returned as a
`TradeRequest`, not raised.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .models import TradeRequest
    from .types import Blocking, KillSwitchView

__all__ = [
    "APIConnectionError",
    "APIError",
    "APITimeoutError",
    "AccountUnavailable",
    "AuthenticationError",
    "BillingHold",
    "BrokersocketError",
    "Conflict",
    "EngineBusy",
    "HistorySyncing",
    "InvalidRequest",
    "KillSwitchEngaged",
    "NoPrice",
    "NotFound",
    "OutcomeUnknown",
    "RangeTooLarge",
    "RateLimited",
    "RuleBlocked",
    "SymbolBusy",
    "TerminalError",
    "TerminalTimeout",
    "TradeNotAccepted",
    "Unavailable",
]


class BrokersocketError(Exception):
    """The base of every exception this SDK raises.

    `idempotency_key` is set on every exception a trade call raises: call again with it to get
    the recorded request, or send the trade if it never arrived. None on other calls.
    """

    idempotency_key: str | None = None


class APIConnectionError(BrokersocketError):
    """The network failed: no usable answer came back."""


class APITimeoutError(APIConnectionError):
    """An attempt ran out of time before its answer arrived."""


class APIError(BrokersocketError):
    """The API refused the call, or answered with something that isn't its JSON.

    `code` is the API's `error` code (None when the answer had none), `body` the parsed JSON
    (None when it wasn't JSON), and `raw` the answer's bytes as they came.
    """

    status: int
    code: str | None
    message: str
    body: Any
    raw: bytes

    def __init__(
        self, message: str, *, status: int, code: str | None, body: Any, raw: bytes
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.body = body
        self.raw = raw

    def __str__(self) -> str:
        label = f"{self.status} {self.code}" if self.code else str(self.status)
        return f"{label}: {self.message}"

    def __repr__(self) -> str:
        return f"{type(self).__name__}(status={self.status}, code={self.code!r})"


class AuthenticationError(APIError):
    """401: no API key, or one that isn't the workspace's current key."""


class NotFound(APIError):
    """404: no such account, order, position, request or symbol, or no such copier, Follower,
    trace, webhook, delivery, rule, rule execution or preset pack in the key's workspace
    (`not_found`)."""


class InvalidRequest(APIError):
    """A field, query parameter or header was refused (422), or a path held a ticket that isn't a
    whole number (400, with no body). Nothing was sent.

    The 422 code `not_supported_on_mt4` means the account is MT4 and the call needs MT5: an
    order check, a stop-limit order, or an expiry at the day's end. `not_supported_on_ctrader`
    means the account is cTrader and the call uses something cTrader can't do: an order check,
    close by, a stop-limit order, an expiry at the day's end, filling other than "ioc" on a
    market order or close, or taking the expiry off a pending order. `filling_unavailable` means
    an MT5 order, check or close left out `type_filling` and the symbol left no mode to pick:
    its details could not be read, or it is a market deal under market execution allowing
    neither "fok" nor "ioc". Name `type_filling` to send it. A symbol the broker doesn't have raises
    NotFound (`no_such_symbol`) instead.

    A copier or rules call refused with `invalid` lists each wrong field in `body["errors"]`, by
    its path in the request (such as "followers.0.settings.sizing.value" or
    "stages.0.when.value"). A body over the size limit is 413 `payload_too_large`.
    """


class RangeTooLarge(APIError):
    """422 range_too_large: ask for a shorter history range."""


class SymbolBusy(APIError):
    """409 symbol_busy: an earlier request on the symbol has no outcome yet. Nothing was sent.

    `blocking` lists those requests with their states. `retry_after` is the answer's Retry-After
    in seconds, or None when a blocking request is `unknown`: look it up instead of retrying.
    """

    blocking: list[Blocking]
    retry_after: int | None

    def __init__(
        self,
        message: str,
        *,
        status: int,
        code: str | None,
        body: Any,
        raw: bytes,
        blocking: list[Blocking],
        retry_after: int | None,
    ) -> None:
        super().__init__(message, status=status, code=code, body=body, raw=raw)
        self.blocking = blocking
        self.retry_after = retry_after


class RateLimited(APIError):
    """429 rate_limited: too many calls, for the key or the client's IP address, or more reads
    at once than the account takes. Nothing reached the account or the copier, webhook or rules
    service.

    `retry_after` is the answer's Retry-After in seconds. Reads and keyed trade calls are tried
    again after it, within `max_retries` and the retry deadline; copier, webhook and rules
    changes are never repeated by the SDK.
    """

    retry_after: int | None

    def __init__(
        self,
        message: str,
        *,
        status: int,
        code: str | None,
        body: Any,
        raw: bytes,
        retry_after: int | None,
    ) -> None:
        super().__init__(message, status=status, code=code, body=body, raw=raw)
        self.retry_after = retry_after


class Conflict(APIError):
    """409 from a copier, webhook or rules call: the change doesn't fit what is there now
    (`conflict`, `too_many_webhooks`, `endpoint_paused`, `not_retrying` or `not_replayable`).
    On a rule, deleting a rule that holds a lock, lifting one that holds none, or the engine
    refusing the lift. Nothing was changed: `message` says why."""


class KillSwitchEngaged(APIError):
    """423 kill_switch_engaged: new exposure is refused until every lock on the kill switch is
    lifted. A rule can hold it too: lifting the account's kill switch takes off only the manual
    lock, and the answer still has `engaged: true` with `message` naming the rule."""


class RuleBlocked(APIError):
    """423 rule_blocked: an automation rule on the account limits how much it may take on and
    this order would go past it. `message` names the rule and its limit. Closing positions,
    cancelling orders and setting stops still work."""


class BillingHold(APIError):
    """423 billing_hold: the account is close-only until the workspace's payment goes through."""


class AccountUnavailable(APIError):
    """503: the account's terminal isn't connected, runs an outdated bridge, or is restarting.

    `kill_switch` is set when engaging the kill switch answered this way: the switch is engaged
    all the same, and the sweep isn't finished.
    """

    kill_switch: KillSwitchView | None

    def __init__(
        self,
        message: str,
        *,
        status: int,
        code: str | None,
        body: Any,
        raw: bytes,
        kill_switch: KillSwitchView | None = None,
    ) -> None:
        super().__init__(message, status=status, code=code, body=body, raw=raw)
        self.kill_switch = kill_switch


class EngineBusy(APIError):
    """503 engine_busy: the account's host had too many calls in flight. Nothing was done."""


class HistorySyncing(APIError):
    """503 history_syncing: the terminal is still loading the symbol's history. Ask again after
    `Retry-After`."""


class Unavailable(APIError):
    """503 engine_unavailable or 504 engine_timeout, on a call that is safe to repeat.

    On engaging an account's kill switch, 503 hosted_ea_not_stopped: its Hosted EAs couldn't be
    stopped, so the switch is not engaged and nothing was closed.

    On a copier, webhook or rules call: 503 not_ready (the gateway hasn't loaded its routing
    table, so nothing was forwarded), host_unavailable (a copier or rule account's host didn't
    answer) or control_unavailable (the gateway didn't get the copier service's or control
    plane's answer). Reads are tried again. A change never is, and after control_unavailable it
    may have been made: read it back before sending it again. On a rule's lift_lock,
    host_unavailable leaves the lock's state unknown: read the rule before trying again.
    """


class TerminalTimeout(APIError):
    """504 terminal_timeout: the account's terminal did not answer within 5 seconds."""


class TerminalError(APIError):
    """503 terminal_error, bad_command or symbol_too_large: the terminal did not give the answer."""


class NoPrice(APIError):
    """503 no_price: the terminal has no price for the symbol yet."""


class OutcomeUnknown(BrokersocketError):
    """A trade call may have reached the account's host, and no recorded request came back.

    The trade may or may not have been sent. Call again with the same `idempotency_key` to get
    the recorded request (or send it, if it never arrived), or read positions and history first.
    `cause` is the last error, `status` and `raw` the last answer's status and bytes, if any.
    """

    idempotency_key: str  # pyright: ignore[reportIncompatibleVariableOverride]
    cause: BrokersocketError
    status: int | None
    raw: bytes | None

    def __init__(
        self,
        *,
        idempotency_key: str,
        cause: BrokersocketError,
        status: int | None,
        raw: bytes | None,
    ) -> None:
        super().__init__(
            "The trade may have reached the account's host, and its outcome is unknown. "
            "Call again with the same idempotency_key to get it, or check positions and "
            f"history. Last error: {cause}"
        )
        self.idempotency_key = idempotency_key  # pyright: ignore[reportIncompatibleVariableOverride]
        self.cause = cause
        self.status = status
        self.raw = raw


class TradeNotAccepted(BrokersocketError):
    """Raised by `TradeRequest.raise_for_state()` for a rejected, not_sent or not_executed
    request."""

    request: TradeRequest

    def __init__(self, request: TradeRequest) -> None:
        super().__init__(f"Request {request.id} is {request.state}: {request.message}")
        self.request = request


# The API's error codes and the exception each raises. Codes not listed raise a plain APIError.
# engine_unavailable and engine_timeout raise Unavailable only on calls that are safe to repeat;
# on a trade call they mean the outcome is unknown (see _core).
ERROR_CLASSES: dict[str, type[APIError]] = {
    "missing_api_key": AuthenticationError,
    "invalid_api_key": AuthenticationError,
    "no_such_account": NotFound,
    "no_such_order": NotFound,
    "no_such_position": NotFound,
    "no_such_request": NotFound,
    "no_such_symbol": NotFound,
    "invalid_request": InvalidRequest,
    "magic_reserved": InvalidRequest,
    # An MT5 order or close left without type_filling whose symbol leaves no mode to pick:
    # nothing sent.
    "filling_unavailable": InvalidRequest,
    "not_supported_on_mt4": InvalidRequest,
    "not_supported_on_ctrader": InvalidRequest,
    "unsupported_media_type": InvalidRequest,
    "idempotency_key_reused": InvalidRequest,
    "history_limit": InvalidRequest,
    "range_too_large": RangeTooLarge,
    "symbol_busy": SymbolBusy,
    "rate_limited": RateLimited,
    "kill_switch_engaged": KillSwitchEngaged,
    "rule_blocked": RuleBlocked,
    "billing_hold": BillingHold,
    "account_not_connected": AccountUnavailable,
    "bridge_outdated": AccountUnavailable,
    "account_restarting": AccountUnavailable,
    # Not AccountUnavailable: on the kill switch that means the switch is engaged all the same.
    "hosted_ea_not_stopped": Unavailable,
    "engine_busy": EngineBusy,
    "history_syncing": HistorySyncing,
    "engine_unavailable": Unavailable,
    "engine_timeout": Unavailable,
    "terminal_timeout": TerminalTimeout,
    "terminal_error": TerminalError,
    "bad_command": TerminalError,
    "symbol_too_large": TerminalError,
    "symbol_unavailable": TerminalError,
    "no_price": NoPrice,
    # Recorded requests come back as TradeRequest. A refusal with one of these codes but no
    # request in its body isn't what the API sends, so it stays a plain APIError.
    "trade_rejected": APIError,
    "not_executed": APIError,
    "not_sent": APIError,
    # The copier, webhook and rules calls' own codes, and the gateway's in front of them.
    "not_found": NotFound,
    "invalid": InvalidRequest,
    "payload_too_large": InvalidRequest,
    "conflict": Conflict,
    "too_many_webhooks": Conflict,
    "endpoint_paused": Conflict,
    "not_retrying": Conflict,
    "not_replayable": Conflict,
    "not_ready": Unavailable,
    "host_unavailable": Unavailable,
    "control_unavailable": Unavailable,
    # 403: a copier refusal the dashboard gets (an unconfirmed email); an API key acts as the
    # workspace, so it isn't expected here.
    "forbidden": APIError,
}
