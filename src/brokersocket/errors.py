"""The exceptions the SDK raises.

An exception means there is no recorded request in hand: either nothing was sent, or the
outcome is unknown and `OutcomeUnknown` carries the idempotency key to resolve it with. A trade
that the trade server rejected, or that the terminal did not send, is returned as a
`TradeRequest`, not raised.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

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
    "PaymentRequired",
    "RangeTooLarge",
    "RateLimited",
    "ReadOnlyAccount",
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
    """401: no API key, or one that isn't the workspace's current key. From the compile or upload
    service, a grant that isn't valid (`invalid_grant`) or is past its time (`expired_grant`):
    ask for a new one."""


class PaymentRequired(APIError):
    """402 payment_required: a hosted EA change on an account whose Hosted EAs aren't paid for (a
    payment is overdue, or a trial ended). Nothing was changed. Not `BillingHold`, which is about
    trading on the account."""


class NotFound(APIError):
    """404: no such account, order, position, request or symbol, or no such copier, Follower,
    trace, webhook, delivery, rule, rule execution, preset pack, Journal trade, playbook, tag,
    hosted EA, chart or data file in the key's workspace (`not_found`). On a compiled program's
    download, its URL has expired: compile again."""


class InvalidRequest(APIError):
    """A field, query parameter or header was refused (422), or a path held a ticket that isn't a
    whole number (400 `invalid_request`, or 400 with no body). Nothing was sent.

    The 422 code `not_supported_on_mt4` means the account is MT4 and the call needs MT5: an
    order check, a stop-limit order, or an expiry at the day's end. `not_supported_on_ctrader`
    means the account is cTrader and the call uses something cTrader can't do: an order check,
    close by, a stop-limit order, an expiry at the day's end, filling other than "ioc" on a
    market order or close, or taking the expiry off a pending order. `filling_unavailable` means
    an MT5 order, check or close left out `type_filling` and the symbol left no mode to pick:
    its details could not be read, or it is a market deal under market execution allowing
    neither "fok" nor "ioc". Name `type_filling` to send it. A symbol the broker doesn't have raises
    NotFound (`no_such_symbol`) instead.

    A copier, rules, journal or hosted EA call refused with `invalid` lists each wrong field in
    `body["errors"]`, by its path in the request (such as "followers.0.settings.sizing.value" or
    "stages.0.when.value"). A body over the size limit, or a data file too large to read, is 413
    `payload_too_large`.

    The compile service refuses source it can't take: `bad_source`, `too_large`,
    `compile_timeout`, and `entry_required` or `entry_not_found`, whose `body["entries"]` lists the
    programs to choose from. The upload service refuses a file it won't host, such as `malware`,
    `dll_import`, `not_a_program` or `not_text`.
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
    """429 rate_limited: too many calls, for the key, the workspace or the client's IP address, or
    more reads at once than the account takes. Nothing reached the account or the copier, webhook,
    rules, journal or hosted EA service. Also `busy` (429 or 503) from the compile or upload
    service, which took nothing in.

    `retry_after` is the answer's Retry-After in seconds. Reads and keyed trade calls are tried
    again after it, within `max_retries` and the retry deadline; copier, webhook, rules, journal
    and hosted EA changes, compiles and uploads are never repeated by the SDK.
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
    """409 from a copier, webhook, rules, journal or hosted EA call: the change doesn't fit what
    is there now (`conflict`, `too_many_webhooks`, `endpoint_paused`, `not_retrying` or
    `not_replayable`). On a rule, deleting a rule that holds a lock, lifting one that holds none,
    or the engine refusing the lift. On a Journal trade, Journal is off for its account, so it
    can't be edited. On hosted EAs, another change is in progress, the account's status doesn't
    allow it or its kill switch is on. Nothing was changed: `message` says why."""


class KillSwitchEngaged(APIError):
    """423 kill_switch_engaged: new exposure is refused until every lock on the kill switch is
    lifted. A rule can hold it too: lifting the account's kill switch takes off only the manual
    lock, and the answer still has `engaged: true` with `message` naming the rule."""


class ReadOnlyAccount(APIError):
    """403 read_only: the account is logged in with its investor (read-only) password, so it
    can't trade. From trade calls, close-all and engaging the kill switch. Nothing was sent, and
    the call is never retried. Change the account's password to its trading (master) password to
    trade. A cTrader account connected with read-only access gets it too: connect its cTrader ID
    again with trading access. Reads still work."""


class RuleBlocked(APIError):
    """423 rule_blocked: an automation rule on the account limits how much it may take on and
    this order would go past it. `message` names the rule and its limit. Closing positions,
    canceling orders and setting stops still work."""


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

    On engaging an account's kill switch, 503 hosted_ea_not_stopped: the switch is engaged and
    blocks new orders, but its Hosted EAs couldn't be stopped, so they may still trade and nothing
    was canceled or closed. The switch view is in `error.body["kill_switch"]`; engage it again
    shortly to stop them and close what is open.

    On a copier, webhook, rules, journal or hosted EA call: 503 not_ready (the gateway hasn't
    loaded its routing table, so nothing was forwarded), host_unavailable (a copier, rule or
    hosted EA account's host didn't answer) or control_unavailable (the gateway didn't get the
    copier service's or control plane's answer). Reads are tried again. A change never is, and
    after control_unavailable it may have been made: read it back before sending it again. On a
    rule's lift_lock, host_unavailable leaves the lock's state unknown: read the rule before
    trying again. On a hosted EA change it leaves the outcome unknown too: read the account with
    `hosted_eas.get()` before trying again.

    When compiling or uploading: 503 compiler_unavailable (nothing can be compiled right now) or
    scanner_unavailable (files can't be scanned, so this one wasn't uploaded).
    """


class TerminalTimeout(APIError):
    """504 terminal_timeout: the account's terminal did not answer within 5 seconds."""


class TerminalError(APIError):
    """503 terminal_error, bad_command or symbol_too_large: the terminal did not give the answer."""


class NoPrice(APIError):
    """503 no_price: the terminal has no price for the symbol yet."""


class OutcomeUnknown(BrokersocketError):
    """A keyed call may have reached Brokersocket, and no answer settled its outcome.

    On a trade call the trade may or may not have been sent. Call again with the same
    `idempotency_key` to get the recorded request (or send it, if it never arrived), or read
    positions and history first. On a partner account create, call again with the same
    `idempotency_key` to get the account, or list your accounts first. `cause` is the last error,
    `status` and `raw` the last answer's status and bytes, if any.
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
        outcome: Literal["trade", "account"] = "trade",
    ) -> None:
        if outcome == "account":
            message = (
                "The account may have been connected, and its outcome is unknown. Call again "
                "with the same idempotency_key to get the account, or list your accounts first. "
                f"Last error: {cause}"
            )
        else:
            message = (
                "The trade may have reached the account's host, and its outcome is unknown. "
                "Call again with the same idempotency_key to get it, or check positions and "
                f"history. Last error: {cause}"
            )
        super().__init__(message)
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
    "read_only": ReadOnlyAccount,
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
    # The copier, webhook, rules, journal and hosted EA calls' own codes, and the gateway's in
    # front of them.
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
    "payment_required": PaymentRequired,
    "compiler_unavailable": Unavailable,
}

# The Partner API's error codes: its own API, so a separate table from the workspace document's.
PARTNER_ERROR_CLASSES: dict[str, type[APIError]] = {
    "invalid_api_key": AuthenticationError,
    "organization_suspended": APIError,
    "slots_exhausted": PaymentRequired,
    "payment_required": PaymentRequired,
    "account_not_found": NotFound,
    "webhook_not_found": NotFound,
    "delivery_not_found": NotFound,
    "not_found": NotFound,
    "idempotency_conflict": Conflict,
    "account_exists": Conflict,
    "account_conflict": Conflict,
    "external_account_id_taken": Conflict,
    "no_active_environment": Conflict,
    "account_deleting": Conflict,
    "account_not_running": Conflict,
    "account_busy": Conflict,
    "credentials_required": Conflict,
    "endpoint_limit": Conflict,
    "endpoint_paused": Conflict,
    "not_replayable": Conflict,
    "idempotency_key_required": InvalidRequest,
    "payload_too_large": InvalidRequest,
    "invalid_request": InvalidRequest,
    "unknown_field": InvalidRequest,
    "unsupported_platform": InvalidRequest,
    "unsupported_credentials": InvalidRequest,
    "server_not_found": InvalidRequest,
    "account_rejected": InvalidRequest,
    "rate_limited": RateLimited,
    "login_throttled": RateLimited,
    "replay_limit": RateLimited,
    "environment_full": Unavailable,
    "environment_unavailable": Unavailable,
    "server_check_unavailable": Unavailable,
    "outcome_unknown": Unavailable,
    "internal_error": APIError,
    "method_not_allowed": APIError,
}

# The compile and upload services' own codes, which the OpenAPI document doesn't list. They apply
# only to those services' answers; a code not here raises what it does from the API.
SERVICE_ERROR_CLASSES: dict[str, type[APIError]] = {
    "invalid_grant": AuthenticationError,
    "expired_grant": AuthenticationError,
    "busy": RateLimited,
    "scanner_unavailable": Unavailable,
    "bad_request": InvalidRequest,
    "too_large": InvalidRequest,
    "bad_source": InvalidRequest,
    "entry_required": InvalidRequest,
    "entry_not_found": InvalidRequest,
    "compile_timeout": InvalidRequest,
    "file_mismatch": InvalidRequest,
    "bad_name": InvalidRequest,
    "not_a_program": InvalidRequest,
    "dll_import": InvalidRequest,
    "not_text": InvalidRequest,
    "malware": InvalidRequest,
}
