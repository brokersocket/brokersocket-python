"""The SDK against the OpenAPI document: nothing in the document goes unhandled.

- The generated code matches the committed snapshot.
- Every account operation has an SDK method, which sends that operation's method and path, and
  handles every response example the document gives for it: a recorded request is returned on a
  trade call whatever its status, and a refusal raises its exception (or OutcomeUnknown when it
  says the trade may have reached the host).
- Every error code has an exception, and every account error code a retry policy for each kind
  of call. Nothing maps a code the document no longer names.
- Every request state is either final or outstanding.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from brokersocket import APIError, BrokersocketError, OutcomeUnknown, TradeRequest
from brokersocket._core import SAFE_POLICY, TRADE_POLICY
from brokersocket._generated.operations import OPERATIONS
from brokersocket._generated.tables import (
    COPIER_ERRORS,
    ERROR_STATUS,
    HOSTED_EA_ERRORS,
    JOURNAL_ERRORS,
    REQUEST_STATES,
    RULE_ERRORS,
    WEBHOOK_ERRORS,
)
from brokersocket.errors import ERROR_CLASSES
from brokersocket.models import FINAL_STATES, OUTSTANDING_STATES

from .fakes import ACCOUNT, BASE_URL, scripted

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "spec"

ORDER = 881402377
POSITION = 881402311
REQUEST = "req_5f0c2a9e41d7b3a8c6e2f190"

# Each account operation in the document: the SDK call that makes it, and the path it must send
# under the account. A new one fails test_every_account_operation_has_a_method until it's added.
# The Trade copier, webhook, rules, journal and hosted EA operations are covered with their
# clients' tests.
Call = Callable[[Any], Any]
CALLS: dict[str, tuple[Call, str]] = {
    "account": (lambda a: a.get(), ""),
    "positions": (lambda a: a.positions.list(), "/positions"),
    "close_all_positions": (
        lambda a: a.positions.close_all(symbol="EURUSD"),
        "/positions/close-all",
    ),
    "pending_orders": (lambda a: a.orders.list(), "/orders"),
    "request": (lambda a: a.requests.get(REQUEST), f"/requests/{REQUEST}"),
    "symbols": (lambda a: a.symbols.list(), "/symbols"),
    "symbol": (lambda a: a.symbols.get("EURUSD"), "/symbols/EURUSD"),
    "tick": (lambda a: a.symbols.tick("EURUSD"), "/symbols/EURUSD/tick"),
    "bars": (
        lambda a: a.symbols.bars("EURUSD", timeframe="H1", count=2),
        "/symbols/EURUSD/bars?timeframe=H1&count=2",
    ),
    "history_deals": (
        lambda a: a.history.deals(1794009600, 1794095999),
        "/history/deals?from=1794009600&to=1794095999",
    ),
    "history_orders": (
        lambda a: a.history.orders(1794009600, 1794095999),
        "/history/orders?from=1794009600&to=1794095999",
    ),
    "kill_switch": (lambda a: a.kill_switch.get(), "/kill-switch"),
    "place_order": (
        lambda a: a.orders.place(symbol="EURUSD", type="buy", volume=0.1, type_filling="ioc"),
        "/orders",
    ),
    "check_order": (
        lambda a: a.orders.check(symbol="EURUSD", type="buy", volume=0.1, type_filling="ioc"),
        "/orders/check",
    ),
    "modify_order": (
        lambda a: a.orders.modify(ORDER, price=1.074, sl=1.069, tp=1.09, type_time="gtc"),
        f"/orders/{ORDER}",
    ),
    "cancel_order": (lambda a: a.orders.cancel(ORDER), f"/orders/{ORDER}"),
    "set_position_levels": (
        lambda a: a.positions.set_levels(POSITION, sl=1.079, tp=1.09),
        f"/positions/{POSITION}",
    ),
    "close_position": (
        lambda a: a.positions.close(POSITION, volume=0.1, type_filling="ioc"),
        f"/positions/{POSITION}/close",
    ),
    "close_by": (
        lambda a: a.positions.close_by(POSITION, position_by=881402350),
        f"/positions/{POSITION}/close-by",
    ),
    "engage_kill_switch": (lambda a: a.kill_switch.engage(deviation=20), "/kill-switch"),
    "lift_kill_switch": (lambda a: a.kill_switch.lift(), "/kill-switch"),
}

# Keyed trade calls that return the answer's own JSON on success, not a recorded request.
JSON_ANSWERS = {"close_all_positions"}


# The exception each refusal raises on a call that is safe to repeat, as the SDK's contract
# names them (independently of the SDK's own table).
SAFE_ERRORS = {
    "missing_api_key": "AuthenticationError",
    "invalid_api_key": "AuthenticationError",
    "no_such_account": "NotFound",
    "no_such_order": "NotFound",
    "no_such_position": "NotFound",
    "no_such_request": "NotFound",
    "no_such_symbol": "NotFound",
    "invalid_request": "InvalidRequest",
    "magic_reserved": "InvalidRequest",
    "filling_unavailable": "InvalidRequest",
    "not_supported_on_mt4": "InvalidRequest",
    "not_supported_on_ctrader": "InvalidRequest",
    "unsupported_media_type": "InvalidRequest",
    "idempotency_key_reused": "InvalidRequest",
    "history_limit": "InvalidRequest",
    "range_too_large": "RangeTooLarge",
    "symbol_busy": "SymbolBusy",
    "kill_switch_engaged": "KillSwitchEngaged",
    "rule_blocked": "RuleBlocked",
    "read_only": "ReadOnlyAccount",
    "billing_hold": "BillingHold",
    "account_not_connected": "AccountUnavailable",
    "bridge_outdated": "AccountUnavailable",
    "account_restarting": "AccountUnavailable",
    "hosted_ea_not_stopped": "Unavailable",
    "engine_busy": "EngineBusy",
    "rate_limited": "RateLimited",
    "history_syncing": "HistorySyncing",
    "engine_unavailable": "Unavailable",
    "engine_timeout": "Unavailable",
    "terminal_timeout": "TerminalTimeout",
    "terminal_error": "TerminalError",
    "bad_command": "TerminalError",
    "symbol_too_large": "TerminalError",
    "symbol_unavailable": "TerminalError",
    "no_price": "NoPrice",
}


def test_generated_code_is_fresh() -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "generate.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


ACCOUNT_OPERATIONS = [op for op in OPERATIONS if op.template.startswith("/v1/accounts/{account}")]


def test_every_account_operation_has_a_method() -> None:
    assert set(CALLS) == {op.id for op in ACCOUNT_OPERATIONS}


def examples() -> list[Any]:
    found: list[Any] = []
    for operation in ACCOUNT_OPERATIONS:
        by_status = json.loads((FIXTURES / f"{operation.id}.json").read_text())
        for status, named in by_status.items():
            for name, body in named.items():
                for flavour in ("sync", "async"):
                    found.append(
                        pytest.param(
                            operation, int(status), body, flavour,
                            id=f"{operation.id}-{status}-{name}-{flavour}",
                        )
                    )  # fmt: skip
    return found


@pytest.mark.parametrize(("operation", "status", "body", "flavour"), examples())
def test_every_documented_answer(operation: Any, status: int, body: Any, flavour: str) -> None:
    call, path = CALLS[operation.id]
    clients = scripted(httpx.Response(status, json=body))
    outcome: Any = None
    raised: Exception | None = None
    try:
        if flavour == "sync":
            outcome = call(clients.sync(max_retries=0).account(ACCOUNT))
        else:
            account = clients.asyncio(max_retries=0).account(ACCOUNT)
            outcome = asyncio.run(awaited(call(account)))
    except BrokersocketError as error:
        raised = error

    (request,) = clients.transport.requests
    assert request.method == operation.method
    assert str(request.url) == f"{BASE_URL}/v1/accounts/{ACCOUNT}{path}"

    if operation.keyed:
        key = request.headers["Idempotency-Key"]
        if operation.id in JSON_ANSWERS and 200 <= status < 300:
            assert raised is None
            assert outcome == body
        elif "request" in body:
            assert raised is None, "a recorded request is returned, whatever its status"
            assert isinstance(outcome, TradeRequest)
            assert (outcome.raw, outcome.http_status, outcome.idempotency_key) == (
                body,
                status,
                key,
            )
        else:
            assert raised is not None
            check_trade_refusal(operation.id, raised, status, body, key)
        return

    assert "Idempotency-Key" not in request.headers
    if 200 <= status < 300:
        assert raised is None
        if operation.id == "request":
            assert isinstance(outcome, TradeRequest)
            assert outcome.raw == body
            assert outcome.http_status == status
        else:
            assert outcome == body
    else:
        assert raised is not None
        assert type(raised).__name__ == SAFE_ERRORS[body["error"]]
        assert isinstance(raised, APIError)
        assert (raised.status, raised.code, raised.body) == (status, body["error"], body)


def check_trade_refusal(
    operation: str, raised: Exception, status: int, body: Any, key: str
) -> None:
    """A refusal on a trade call: its own error, or OutcomeUnknown when it may have been sent."""
    code = body["error"]
    if code in MAYBE_SENT or code in MAYBE_SENT_BY.get(operation, set()):
        assert isinstance(raised, OutcomeUnknown)
        assert raised.idempotency_key == key
        # engine_* would mean "safe to repeat" as Unavailable, so their cause is a plain APIError.
        cause = "APIError" if code in MAYBE_SENT else SAFE_ERRORS[code]
        assert type(raised.cause).__name__ == cause
        assert raised.status == status
        return
    assert type(raised).__name__ == SAFE_ERRORS[code]
    assert isinstance(raised, APIError)
    assert raised.idempotency_key == key
    assert (raised.status, raised.code, raised.body) == (status, code, body)


async def awaited(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


# On a trade call these say the trade may have reached the account's host.
MAYBE_SENT = {"engine_unavailable", "engine_timeout"}
# Placing an order or closing a position documents these from the terminal's read of the symbol
# when type_filling is left out. CALLS names type_filling, so no symbol is read and they may have
# been sent. A close still reads its position first, so its terminal_timeout sent nothing.
MAYBE_SENT_BY = {
    "place_order": {"terminal_error", "terminal_timeout"},
    "close_position": {"terminal_error"},
}


REFUSAL_CODES = {
    *COPIER_ERRORS,
    *WEBHOOK_ERRORS,
    *RULE_ERRORS,
    *JOURNAL_ERRORS,
    *HOSTED_EA_ERRORS,
}


def documented_codes() -> set[str]:
    """Every error code the document names: its table, its refusal enums and its examples."""
    codes = set(ERROR_STATUS) | REFUSAL_CODES
    for fixture in FIXTURES.glob("*.json"):
        for named in json.loads(fixture.read_text()).values():
            codes.update(body["error"] for body in named.values() if "error" in body)
    return codes


def test_every_error_code_has_an_exception_and_a_policy() -> None:
    codes = set(ERROR_STATUS)
    documented = documented_codes()
    assert codes | REFUSAL_CODES <= set(ERROR_CLASSES)
    assert set(ERROR_CLASSES) <= documented, "errors.ERROR_CLASSES has a code no longer used"
    assert codes == set(TRADE_POLICY), "_core.TRADE_POLICY"
    assert codes <= set(SAFE_POLICY) <= documented, "_core.SAFE_POLICY"


def test_every_request_state_is_final_or_outstanding() -> None:
    states = set(REQUEST_STATES)
    assert states == FINAL_STATES | OUTSTANDING_STATES
    assert not FINAL_STATES & OUTSTANDING_STATES
