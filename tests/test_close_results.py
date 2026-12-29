"""What a close realized, close-all's opt-in flatten, and MT5's filling mode left to the symbol
on orders and closes.

Each test replays answers at the HTTP transport (the document's own examples where it has one)
and runs on both the sync and the async client.
"""

from __future__ import annotations

import asyncio
import inspect
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from brokersocket import (
    InvalidRequest,
    NotFound,
    OutcomeUnknown,
    TerminalError,
    TerminalTimeout,
    TradeRequest,
)

from .fakes import ACCOUNT, Clients, answer_lost, respond, scripted

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "spec"
POSITION = 881402311
FLAVOURS = ["sync", "async"]


def documented(operation: str, status: str, name: str) -> dict[str, Any]:
    """A response example from the API document, fresh each time."""
    examples = json.loads((FIXTURES / f"{operation}.json").read_text())
    return examples[status][name]


def run(clients: Clients, flavour: str, call: Callable[[Any], Any]) -> Any:
    """Make the call on the sync or the async client, with the default retries."""
    if flavour == "sync":
        return call(clients.sync().account(ACCOUNT))

    async def awaited() -> Any:
        value = call(clients.asyncio().account(ACCOUNT))
        return await value if inspect.isawaitable(value) else value

    return asyncio.run(awaited())


def sent_body(request: httpx.Request) -> Any:
    return json.loads(request.content) if request.content else None


KNOWN = {
    "status": "known",
    "profit": 12.1,
    "commission": -0.35,
    "swap": -0.42,
    "fee": 0,
    "currency": "USD",
    "deals": [771203498],
}


# What a close realized, on every path that answers a close.


@pytest.mark.parametrize("flavour", FLAVOURS)
@pytest.mark.parametrize(
    ("status", "example", "realised_status"),
    [("200", "done", "known"), ("202", "pending", "pending"), ("202", "unknown", "unknown")],
)
def test_a_close_answers_what_it_realised(
    flavour: str, status: str, example: str, realised_status: str
) -> None:
    body = documented("close_position", status, example)
    clients = scripted(respond(int(status), body))

    closed = run(
        clients, flavour, lambda a: a.positions.close(POSITION, volume=0.1, type_filling="ioc")
    )

    assert isinstance(closed, TradeRequest)
    assert closed.realised == body["realised"]
    assert closed.realised is not None
    assert closed.realised["status"] == realised_status
    if realised_status == "known":
        assert "profit" in closed.realised
        assert closed.realised["profit"] == 12.1
        assert closed.realised["currency"] == "USD"
    else:  # no amounts, and never 0 in their place
        assert set(closed.realised) == {"status", "deals"}
    assert sent_body(clients.transport.requests[0])["type_filling"] == "ioc"


@pytest.mark.parametrize("flavour", FLAVOURS)
@pytest.mark.parametrize(
    ("status", "example"), [("200", "done"), ("202", "pending"), ("202", "unknown")]
)
def test_a_close_by_answers_what_both_positions_realised(
    flavour: str, status: str, example: str
) -> None:
    body = documented("close_by", status, example)
    clients = scripted(respond(int(status), body))

    closed = run(clients, flavour, lambda a: a.positions.close_by(POSITION, position_by=881402350))

    assert closed.realised == body["realised"]


@pytest.mark.parametrize("flavour", FLAVOURS)
@pytest.mark.parametrize(
    ("example", "realised"),
    [
        ("closed", KNOWN),
        ("closed_deals_pending", {"status": "pending", "deals": []}),
        # An order that only opened, and a rejection, closed nothing: no `realised` at all.
        ("done", None),
        ("trade_rejected", None),
        ("not_sent", None),
        ("pending", None),
    ],
)
def test_a_lookup_answers_what_the_request_realised(
    flavour: str, example: str, realised: dict[str, Any] | None
) -> None:
    clients = scripted(respond(200, documented("request", "200", example)))

    request = run(clients, flavour, lambda a: a.requests.get("req_5f0c2a9e41d7b3a8c6e2f190"))

    assert request.realised == realised


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_a_lookup_later_finds_the_deals_a_close_was_waiting_for(flavour: str) -> None:
    clients = scripted(
        respond(200, documented("request", "200", "closed_deals_pending")),
        respond(200, documented("request", "200", "closed")),
    )
    request_id = "req_5f0c2a9e41d7b3a8c6e2f190"

    first = run(clients, flavour, lambda a: a.requests.get(request_id))
    later = run(clients, flavour, lambda a: a.requests.get(request_id))

    assert first.state == later.state == "completed"
    assert first.realised == {"status": "pending", "deals": []}
    assert later.realised == KNOWN


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_wait_returns_a_final_close_without_waiting_for_its_deals(flavour: str) -> None:
    """A completed close is final, so wait() returns it: its deals may still be on their way."""
    clients = scripted(respond(200, documented("request", "200", "closed_deals_pending")))

    request = run(clients, flavour, lambda a: a.requests.wait("req_5f0c2a9e41d7b3a8c6e2f190"))

    assert request.final
    assert request.realised == {"status": "pending", "deals": []}
    assert len(clients.transport.requests) == 1


@pytest.mark.parametrize("flavour", FLAVOURS)
@pytest.mark.parametrize("realised", [KNOWN, {"status": "unknown", "deals": []}])
def test_a_netting_order_answers_what_it_realised(flavour: str, realised: dict[str, Any]) -> None:
    body = {**documented("place_order", "200", "done"), "realised": realised}
    clients = scripted(respond(200, body))

    order = run(clients, flavour, lambda a: a.orders.place(symbol="EURUSD", type="sell", volume=1))

    assert order.realised == realised


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_an_order_that_only_opened_realised_nothing(flavour: str) -> None:
    clients = scripted(respond(200, documented("place_order", "200", "done")))

    order = run(clients, flavour, lambda a: a.orders.place(symbol="EURUSD", type="buy", volume=1))

    assert order.realised is None


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_the_kill_switch_answers_what_each_close_realised(flavour: str) -> None:
    body = documented("engage_kill_switch", "200", "flat")
    clients = scripted(respond(200, body))

    outcome = run(clients, flavour, lambda a: a.kill_switch.engage(deviation=20))

    assert outcome == body
    (swept,) = outcome["closed"]
    assert TradeRequest(swept["request"]).realised == KNOWN


# close_all: the default is unchanged, cancel_pending is opt-in.


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_close_all_by_default_sends_no_body_and_leaves_pending_orders(flavour: str) -> None:
    body = documented("close_all_positions", "200", "flat")
    clients = scripted(respond(200, body))

    outcome = run(clients, flavour, lambda a: a.positions.close_all())

    (request,) = clients.transport.requests
    assert request.content == b""
    assert "Idempotency-Key" in request.headers
    assert outcome == body
    assert "cancellations" not in outcome
    assert TradeRequest(outcome["closed"][0]["request"]).realised == KNOWN


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_close_all_filters_send_no_cancel_pending(flavour: str) -> None:
    clients = scripted(respond(200, documented("close_all_positions", "200", "flat")))

    run(clients, flavour, lambda a: a.positions.close_all(symbol="EURUSD", deviation=20))

    assert sent_body(clients.transport.requests[0]) == {"symbol": "EURUSD", "deviation": 20}


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_close_all_with_cancel_pending_answers_the_flattened_account(flavour: str) -> None:
    body = documented("close_all_positions", "200", "flattened")
    clients = scripted(respond(200, body))

    outcome = run(clients, flavour, lambda a: a.positions.close_all(cancel_pending=True))

    assert sent_body(clients.transport.requests[0]) == {"cancel_pending": True}
    assert outcome == body
    assert outcome["flat"] is True
    assert [order["order"] for order in outcome["cancellations"]] == [881402377]
    assert outcome["cancel_failed"] == []
    assert outcome["orders_remaining"] == 0


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_close_all_cancel_pending_false_is_sent_as_given(flavour: str) -> None:
    clients = scripted(respond(200, documented("close_all_positions", "200", "flat")))

    run(clients, flavour, lambda a: a.positions.close_all(cancel_pending=False))

    assert sent_body(clients.transport.requests[0]) == {"cancel_pending": False}


def not_flat() -> dict[str, Any]:
    """A flatten that left work: a close sent with no deals yet, a rejected cancellation, and a
    position and an order nothing reached the broker for. Both counts are 0, yet not flat."""
    closed = documented("close_position", "202", "unknown")
    rejected = documented("request", "200", "trade_rejected")
    return {
        "flat": False,
        "closed": [{"position": POSITION, "request": closed}],
        "failed": [
            {
                "position": 881402350,
                "symbol": "GBPUSD",
                "error": "not_sent",
                "message": "The terminal did not send the close.",
                "request": "req_8e1f4a7c2d5b9e0a3c6f1d24",
            }
        ],
        "remaining": 0,
        "cancellations": [{"order": 881402377, "request": rejected}],
        "cancel_failed": [
            {
                "order": 881402378,
                "symbol": "EURUSD",
                "error": "symbol_busy",
                "message": "An earlier request on EURUSD has no outcome yet.",
                "blocking": [{"request": closed["request"], "state": "unknown"}],
                "retry_after": 2,
            }
        ],
        "orders_remaining": 0,
        "message": "Not flat: req_5f0c2a9e41d7b3a8c6e2f190 has no known outcome yet.",
    }


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_a_partial_flatten_is_returned_with_what_was_sent_and_what_was_not(flavour: str) -> None:
    body = not_flat()
    clients = scripted(respond(200, body))

    outcome = run(clients, flavour, lambda a: a.positions.close_all(cancel_pending=True))

    assert outcome == body
    assert outcome["flat"] is False
    assert (outcome["remaining"], outcome["orders_remaining"]) == (0, 0)
    assert TradeRequest(outcome["closed"][0]["request"]).realised == {
        "status": "unknown",
        "deals": [],
    }
    assert TradeRequest(outcome["cancellations"][0]["request"]).state == "rejected"
    assert outcome["failed"][0]["request"] == "req_8e1f4a7c2d5b9e0a3c6f1d24"
    assert outcome["cancel_failed"][0]["retry_after"] == 2
    assert len(clients.transport.requests) == 1, "an answer is never retried, whatever it says"


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_the_same_key_retries_the_flatten_and_a_new_key_is_a_new_one(flavour: str) -> None:
    clients = scripted(
        respond(200, not_flat()),
        respond(200, not_flat()),
        respond(200, documented("close_all_positions", "200", "flattened")),
    )

    def flatten(key: str | None) -> Callable[[Any], Any]:
        return lambda a: a.positions.close_all(cancel_pending=True, idempotency_key=key)

    run(clients, flavour, flatten("k1"))
    run(clients, flavour, flatten("k1"))
    run(clients, flavour, flatten(None))

    first, again, fresh = clients.transport.requests
    assert first.headers["Idempotency-Key"] == again.headers["Idempotency-Key"] == "k1"
    assert first.content == again.content == fresh.content
    assert fresh.headers["Idempotency-Key"] != "k1"


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_a_lost_flatten_is_retried_with_the_same_key_and_body(flavour: str) -> None:
    body = documented("close_all_positions", "200", "flattened")
    clients = scripted(
        answer_lost(),
        respond(503, {"error": "engine_unavailable", "message": "The host is away."}),
        respond(200, body),
    )

    outcome = run(clients, flavour, lambda a: a.positions.close_all(cancel_pending=True))

    assert outcome == body
    sent = clients.transport.requests
    assert len(sent) == 3
    assert len({request.headers["Idempotency-Key"] for request in sent}) == 1
    assert {request.content for request in sent} == {b'{"cancel_pending":true}'}


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_a_flatten_that_never_answers_is_outcome_unknown_with_its_key(flavour: str) -> None:
    clients = scripted(answer_lost(), answer_lost(), answer_lost())

    with pytest.raises(OutcomeUnknown) as raised:
        run(clients, flavour, lambda a: a.positions.close_all(cancel_pending=True))

    keys = {request.headers["Idempotency-Key"] for request in clients.transport.requests}
    assert keys == {raised.value.idempotency_key}


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_a_key_reused_with_another_body_is_refused_once(flavour: str) -> None:
    refusal = documented("close_all_positions", "422", "idempotency_key_reused")
    clients = scripted(respond(422, refusal))

    with pytest.raises(InvalidRequest) as raised:
        run(
            clients,
            flavour,
            lambda a: a.positions.close_all(cancel_pending=True, idempotency_key="k1"),
        )

    assert raised.value.code == "idempotency_key_reused"
    assert raised.value.idempotency_key == "k1"
    assert len(clients.transport.requests) == 1


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_cancel_pending_with_a_filter_is_left_to_the_api_to_refuse(flavour: str) -> None:
    refusal = {"error": "invalid_request", "message": "cancel_pending takes no symbol"}
    clients = scripted(respond(422, refusal))

    with pytest.raises(InvalidRequest):
        run(clients, flavour, lambda a: a.positions.close_all(symbol="EURUSD", cancel_pending=True))

    (request,) = clients.transport.requests
    assert sent_body(request) == {"symbol": "EURUSD", "cancel_pending": True}


# MT5's filling mode: left to the symbol unless named.


@pytest.mark.parametrize("flavour", FLAVOURS)
@pytest.mark.parametrize(("order_type", "mode"), [("buy", "fok"), ("buy_limit", "return")])
def test_an_order_without_type_filling_reports_the_mode_the_symbol_gave(
    flavour: str, order_type: str, mode: str
) -> None:
    body = documented("place_order", "200", "done")
    body["sent"] = {**body["sent"], "type": order_type, "type_filling": mode}
    clients = scripted(respond(200, body))

    order = run(
        clients,
        flavour,
        lambda a: a.orders.place(symbol="EURUSD", type=order_type, volume=0.1, price=1.07),
    )

    assert "type_filling" not in sent_body(clients.transport.requests[0])
    assert order.sent["type_filling"] == mode


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_a_named_type_filling_is_sent_as_given(flavour: str) -> None:
    clients = scripted(respond(200, documented("place_order", "200", "done")))

    run(
        clients,
        flavour,
        lambda a: a.orders.place(symbol="EURUSD", type="buy", volume=0.1, type_filling="ioc"),
    )

    assert sent_body(clients.transport.requests[0])["type_filling"] == "ioc"


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_a_symbol_with_no_mode_to_pick_refuses_the_order_and_sends_nothing(flavour: str) -> None:
    refusal = documented("place_order", "422", "filling_unavailable")
    clients = scripted(respond(422, refusal))

    with pytest.raises(InvalidRequest) as raised:
        run(clients, flavour, lambda a: a.orders.place(symbol="EURUSD", type="buy", volume=0.1))

    assert not isinstance(raised.value, OutcomeUnknown)
    assert raised.value.code == "filling_unavailable"
    (request,) = clients.transport.requests
    assert raised.value.idempotency_key == request.headers["Idempotency-Key"]


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_a_check_without_type_filling_shows_the_mode_or_the_refusal(flavour: str) -> None:
    passed = documented("check_order", "200", "passed")
    clients = scripted(
        respond(200, passed), respond(422, documented("check_order", "422", "filling_unavailable"))
    )

    def check(account: Any) -> Any:
        return account.orders.check(symbol="EURUSD", type="buy", volume=0.1)

    assert run(clients, flavour, check)["sent"]["type_filling"] == "ioc"
    with pytest.raises(InvalidRequest) as raised:
        run(clients, flavour, check)

    assert raised.value.code == "filling_unavailable"
    for request in clients.transport.requests:
        assert "type_filling" not in sent_body(request)
        assert "Idempotency-Key" not in request.headers


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_a_symbol_the_broker_lacks_refuses_the_order_once(flavour: str) -> None:
    clients = scripted(respond(404, documented("place_order", "404", "no_such_symbol")))

    with pytest.raises(NotFound) as raised:
        run(clients, flavour, lambda a: a.orders.place(symbol="XAUUSD.r", type="buy", volume=0.1))

    assert raised.value.code == "no_such_symbol"
    assert len(clients.transport.requests) == 1


def terminal(operation: str, status: str, code: str) -> httpx.Response:
    return respond(int(status), documented(operation, status, code))


def place_buy(**fields: Any) -> Callable[[Any], Any]:
    return lambda a: a.orders.place(symbol="EURUSD", type="buy", volume=0.1, **fields)


def close_part(**fields: Any) -> Callable[[Any], Any]:
    return lambda a: a.positions.close(POSITION, volume=0.04, **fields)


# Placing an order and closing a position both read the symbol first when type_filling is left out.
TRADES = {"place_order": place_buy, "close_position": close_part}


@pytest.mark.parametrize("flavour", FLAVOURS)
@pytest.mark.parametrize("operation", TRADES)
@pytest.mark.parametrize(
    ("status", "code"), [("503", "terminal_error"), ("504", "terminal_timeout")]
)
def test_a_failed_symbol_read_is_retried_with_the_same_key(
    flavour: str, operation: str, status: str, code: str
) -> None:
    clients = scripted(
        terminal(operation, status, code), respond(200, documented(operation, "200", "done"))
    )

    request = run(clients, flavour, TRADES[operation]())

    assert request.state == "completed"
    first, second = clients.transport.requests
    assert first.headers["Idempotency-Key"] == second.headers["Idempotency-Key"]
    assert first.content == second.content
    assert "type_filling" not in sent_body(first)


@pytest.mark.parametrize("flavour", FLAVOURS)
@pytest.mark.parametrize("operation", TRADES)
@pytest.mark.parametrize(
    ("status", "code", "error", "attempts"),
    [
        ("503", "terminal_error", TerminalError, 2),  # tried once more, as on a read
        ("504", "terminal_timeout", TerminalTimeout, 3),  # the client's retries
    ],
)
def test_a_symbol_read_that_keeps_failing_says_nothing_was_sent(
    flavour: str, operation: str, status: str, code: str, error: type[Exception], attempts: int
) -> None:
    """With type_filling left out, the terminal reads the symbol before recording anything."""
    clients = scripted(*(terminal(operation, status, code) for _ in range(3)))

    with pytest.raises(error) as raised:
        run(clients, flavour, TRADES[operation]())

    assert not isinstance(raised.value, OutcomeUnknown)
    sent = clients.transport.requests
    assert len(sent) == attempts
    assert {request.headers["Idempotency-Key"] for request in sent} == {
        getattr(raised.value, "idempotency_key", None)
    }


@pytest.mark.parametrize("flavour", FLAVOURS)
@pytest.mark.parametrize(
    ("operation", "status", "code"),
    [
        ("place_order", "503", "terminal_error"),
        ("place_order", "504", "terminal_timeout"),
        ("close_position", "503", "terminal_error"),
    ],
)
def test_a_terminal_failure_with_a_named_mode_may_have_been_sent(
    flavour: str, operation: str, status: str, code: str
) -> None:
    """A named mode means no symbol read, so nothing says the trade wasn't recorded."""
    clients = scripted(*(terminal(operation, status, code) for _ in range(3)))

    with pytest.raises(OutcomeUnknown) as raised:
        run(clients, flavour, TRADES[operation](type_filling="ioc"))

    keys = {request.headers["Idempotency-Key"] for request in clients.transport.requests}
    assert keys == {raised.value.idempotency_key}


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_a_close_timing_out_with_a_named_mode_says_nothing_was_sent(flavour: str) -> None:
    """A close reads its position whatever the mode, and that read is what timed out."""
    clients = scripted(*(terminal("close_position", "504", "terminal_timeout") for _ in range(3)))

    with pytest.raises(TerminalTimeout) as raised:
        run(clients, flavour, close_part(type_filling="ioc"))

    assert not isinstance(raised.value, OutcomeUnknown)
    sent = clients.transport.requests
    assert len(sent) == 3
    assert {request.headers["Idempotency-Key"] for request in sent} == {
        raised.value.idempotency_key
    }


@pytest.mark.parametrize("flavour", FLAVOURS)
@pytest.mark.parametrize("operation", TRADES)
@pytest.mark.parametrize(
    ("status", "code"), [("503", "terminal_error"), ("504", "terminal_timeout")]
)
def test_a_symbol_read_failing_after_a_lost_answer_is_still_outcome_unknown(
    flavour: str, operation: str, status: str, code: str
) -> None:
    """The first attempt may have been recorded, whatever the later ones say."""
    clients = scripted(
        answer_lost(), terminal(operation, status, code), terminal(operation, status, code)
    )

    with pytest.raises(OutcomeUnknown):
        run(clients, flavour, TRADES[operation]())


@pytest.mark.parametrize("flavour", FLAVOURS)
@pytest.mark.parametrize("volume", [0.1, 0.04])  # the whole position, and part of it
def test_a_close_without_type_filling_reports_the_mode_the_symbol_gave(
    flavour: str, volume: float
) -> None:
    body = documented("close_position", "200", "done")
    body["sent"] = {**body["sent"], "volume": volume, "type_filling": "fok"}
    clients = scripted(respond(200, body))

    closed = run(clients, flavour, lambda a: a.positions.close(POSITION, volume=volume))

    assert sent_body(clients.transport.requests[0]) == {"volume": volume}
    assert closed.sent["type_filling"] == "fok"
    assert closed.realised == KNOWN


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_a_close_with_a_named_mode_sends_it_as_given(flavour: str) -> None:
    clients = scripted(respond(200, documented("close_position", "200", "done")))

    run(clients, flavour, lambda a: a.positions.close(POSITION, volume=0.1, type_filling="ioc"))

    assert sent_body(clients.transport.requests[0]) == {"volume": 0.1, "type_filling": "ioc"}


@pytest.mark.parametrize("flavour", FLAVOURS)
@pytest.mark.parametrize("volume", [0.1, 0.04])
def test_a_close_whose_symbol_leaves_no_mode_is_refused_and_nothing_sent(
    flavour: str, volume: float
) -> None:
    refusal = documented("close_position", "422", "filling_unavailable")
    clients = scripted(respond(422, refusal))

    with pytest.raises(InvalidRequest) as raised:
        run(clients, flavour, lambda a: a.positions.close(POSITION, volume=volume))

    assert not isinstance(raised.value, OutcomeUnknown)
    assert raised.value.code == "filling_unavailable"
    (request,) = clients.transport.requests
    assert raised.value.idempotency_key == request.headers["Idempotency-Key"]


@pytest.mark.parametrize("flavour", FLAVOURS)
def test_a_close_whose_symbol_the_broker_lacks_is_refused_once(flavour: str) -> None:
    clients = scripted(respond(404, documented("close_position", "404", "no_such_symbol")))

    with pytest.raises(NotFound) as raised:
        run(clients, flavour, close_part())

    assert raised.value.code == "no_such_symbol"
    (request,) = clients.transport.requests
    assert raised.value.idempotency_key == request.headers["Idempotency-Key"]
