"""Runs every case in conformance/ through the real client, sync and async.

Each case scripts the answers to one call. The client gets a fake transport, clock and sleep, so
nothing waits and nothing leaves the process. See conformance/README.md.
"""

from __future__ import annotations

import asyncio
import base64
import json
import random
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, cast

import httpx
import pytest

from brokersocket import AsyncBrokersocket, Brokersocket, OutcomeUnknown, TradeRequest

from .fakes import ACCOUNT, BASE_URL, Clients, CutShort, FakeClock, Transport

FOLDER = Path(__file__).resolve().parent.parent / "conformance"
CASE_FILES = ("call-cases.json", "extra-cases.json")

Json = Any


def load() -> tuple[Json, list[Json]]:
    main = json.loads((FOLDER / "call-cases.json").read_text())
    cases: list[Json] = list(main["cases"])
    extra = FOLDER / "extra-cases.json"
    if extra.exists():
        more = json.loads(extra.read_text())
        main["calls"] = {**main["calls"], **more.get("calls", {})}
        main["bodies"] = {**main["bodies"], **more.get("bodies", {})}
        cases += more["cases"]
    return main, cases


SUITE, CASES = load()


def resolve(value: Json) -> Json:
    if isinstance(value, dict) and set(cast(dict[str, Json], value)) == {"use"}:
        return SUITE["bodies"][value["use"]]
    return value


def reply_for(attempt: Json) -> httpx.Response | Exception:
    if attempt.get("fail") == "connect":
        return httpx.ConnectError("connection refused")
    if attempt.get("fail") == "after_write":
        # A reset rather than a timeout: a timeout is the subclass APITimeoutError, and the
        # cases name the exact class.
        return httpx.ReadError("connection reset after the request was written")
    answer = attempt["respond"]
    status: int = answer["status"]
    headers: dict[str, str] = answer.get("headers", {})
    if answer.get("body_error"):
        return httpx.Response(status, headers=headers, stream=CutShort())
    if "text" in answer:
        return httpx.Response(status, headers=headers, content=answer["text"].encode())
    if "base64" in answer:
        return httpx.Response(
            status,
            headers={"Content-Type": "application/octet-stream", **headers},
            content=base64.b64decode(answer["base64"]),
        )
    content = json.dumps(resolve(answer["body"])).encode()
    return httpx.Response(
        status, headers={"Content-Type": "application/json", **headers}, content=content
    )


ORDER_ID = 881402377
POSITION_ID = 881402311
REQUEST_ID = "req_5f0c2a9e41d7b3a8c6e2f190"
COPIER_ID = "cp_01kc3m9qf2v8s5t6x4b0c1d2e7"
FOLLOWER_ID = "cf_01kc3m9qf3a1b2c3d4e5f6g7h8"
WEBHOOK_ID = "wh_01j7k3m9qf2v8s5t6x4b0c1d2e"
DELIVERY_ID = "wdl_01j7k3m9qf2v8s5t6x4b0c1d2e"
RULE_ID = "rl_01kc3m9qf2v8s5t6x4b0c1d2e7"
JOURNAL_TRADE_ID = "jt_01kc3m9qp1a2b3c4d5e6f7a8b9"
EA_ACCOUNT = "acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f"
EA_FILE_ID = "3f1c2d3e-4a5b-4c6d-8e7f-0a1b2c3d4e5f"


def sync_call(client: Brokersocket, case: Json) -> Any:
    call = case["call"]
    key = case.get("idempotency_key")
    body = SUITE["calls"][call].get("body", {})
    account = client.account(ACCOUNT)
    if call in ("place_order", "place_order_mt4"):
        return account.orders.place(**body, idempotency_key=key)
    if call == "cancel_order":
        return account.orders.cancel(ORDER_ID, idempotency_key=key)
    if call == "check_order":
        return account.orders.check(**body)
    if call == "close_by":
        return account.positions.close_by(POSITION_ID, **body, idempotency_key=key)
    if call == "engage_kill_switch":
        return account.kill_switch.engage()
    if call == "list_positions":
        return account.positions.list()
    if call == "close_all_positions":
        return account.positions.close_all(**body, idempotency_key=key)
    if call == "list_symbols":
        return account.symbols.list()
    if call == "get_tick":
        return account.symbols.tick("EURUSD")
    if call == "get_bars":
        return account.symbols.bars("EURUSD", timeframe="H1", count=2)
    if call == "history_deals":
        return account.history.deals(1794009600, 1794095999)
    if call == "get_request":
        return account.requests.get(REQUEST_ID)
    if call == "list_copiers":
        return client.copiers.list()
    if call == "get_copier":
        return client.copiers.get(COPIER_ID)
    if call == "update_copier":
        return client.copiers.update(COPIER_ID, body)
    if call == "remove_follower":
        return client.copiers.remove_follower(COPIER_ID, FOLLOWER_ID)
    if call == "create_webhook":
        return client.webhooks.create(body)
    if call == "replay_webhook_delivery":
        return client.webhooks.replay_delivery(WEBHOOK_ID, DELIVERY_ID)
    if call == "preview_rule":
        return client.rules.preview(body)
    if call == "list_rules":
        return client.rules.list()
    if call == "lift_rule_lock":
        return client.rules.lift_lock(RULE_ID, body)
    if call == "delete_rule":
        return client.rules.delete(RULE_ID)
    if call == "list_journal_trades":
        return client.journal.trades(outcome="win", per_page=50)
    if call == "update_journal_trade":
        return client.journal.update_trade(JOURNAL_TRADE_ID, body)
    if call == "list_hosted_eas":
        return client.hosted_eas.list()
    if call == "create_ea_compile_url":
        return client.hosted_eas.create_compile_url(body)
    if call == "attach_hosted_ea":
        return client.hosted_eas.attach(EA_ACCOUNT, body)
    if call == "control_hosted_ea":
        return client.hosted_eas.control(EA_ACCOUNT, body)
    if call == "delete_hosted_ea":
        return client.hosted_eas.delete(EA_ACCOUNT, EA_FILE_ID)
    if call == "read_hosted_ea_data_file":
        return client.hosted_eas.read_data_file(EA_ACCOUNT, "levels.csv")
    raise NotImplementedError(call)


async def async_call(client: AsyncBrokersocket, case: Json) -> Any:
    call = case["call"]
    key = case.get("idempotency_key")
    body = SUITE["calls"][call].get("body", {})
    account = client.account(ACCOUNT)
    if call in ("place_order", "place_order_mt4"):
        return await account.orders.place(**body, idempotency_key=key)
    if call == "cancel_order":
        return await account.orders.cancel(ORDER_ID, idempotency_key=key)
    if call == "check_order":
        return await account.orders.check(**body)
    if call == "close_by":
        return await account.positions.close_by(POSITION_ID, **body, idempotency_key=key)
    if call == "engage_kill_switch":
        return await account.kill_switch.engage()
    if call == "list_positions":
        return await account.positions.list()
    if call == "close_all_positions":
        return await account.positions.close_all(**body, idempotency_key=key)
    if call == "list_symbols":
        return await account.symbols.list()
    if call == "get_tick":
        return await account.symbols.tick("EURUSD")
    if call == "get_bars":
        return await account.symbols.bars("EURUSD", timeframe="H1", count=2)
    if call == "history_deals":
        return await account.history.deals(1794009600, 1794095999)
    if call == "get_request":
        return await account.requests.get(REQUEST_ID)
    if call == "list_copiers":
        return await client.copiers.list()
    if call == "get_copier":
        return await client.copiers.get(COPIER_ID)
    if call == "update_copier":
        return await client.copiers.update(COPIER_ID, body)
    if call == "remove_follower":
        return await client.copiers.remove_follower(COPIER_ID, FOLLOWER_ID)
    if call == "create_webhook":
        return await client.webhooks.create(body)
    if call == "replay_webhook_delivery":
        return await client.webhooks.replay_delivery(WEBHOOK_ID, DELIVERY_ID)
    if call == "preview_rule":
        return await client.rules.preview(body)
    if call == "list_rules":
        return await client.rules.list()
    if call == "lift_rule_lock":
        return await client.rules.lift_lock(RULE_ID, body)
    if call == "delete_rule":
        return await client.rules.delete(RULE_ID)
    if call == "list_journal_trades":
        return await client.journal.trades(outcome="win", per_page=50)
    if call == "update_journal_trade":
        return await client.journal.update_trade(JOURNAL_TRADE_ID, body)
    if call == "list_hosted_eas":
        return await client.hosted_eas.list()
    if call == "create_ea_compile_url":
        return await client.hosted_eas.create_compile_url(body)
    if call == "attach_hosted_ea":
        return await client.hosted_eas.attach(EA_ACCOUNT, body)
    if call == "control_hosted_ea":
        return await client.hosted_eas.control(EA_ACCOUNT, body)
    if call == "delete_hosted_ea":
        return await client.hosted_eas.delete(EA_ACCOUNT, EA_FILE_ID)
    if call == "read_hosted_ea_data_file":
        return await client.hosted_eas.read_data_file(EA_ACCOUNT, "levels.csv")
    raise NotImplementedError(call)


def params() -> list[Any]:
    return [
        pytest.param(case, flavour, id=f"{case['id']}-{flavour}")
        for case in CASES
        for flavour in ("sync", "async")
    ]


@pytest.mark.parametrize(("case", "flavour"), params())
def test_case(case: Json, flavour: str) -> None:
    clock = FakeClock()
    transport = Transport(
        [reply_for(a) for a in case["attempts"]],
        clock,
        [a.get("elapsed", 0.0) for a in case["attempts"]],
    )
    clients = Clients(transport, clock, random.Random(case["id"]).random)
    options = {**SUITE["defaults"], **case.get("options", {})}

    outcome: Any = None
    raised: BaseException | None = None
    try:
        if flavour == "sync":
            with clients.sync(**options) as client:
                outcome = sync_call(client, case)
        else:
            outcome = asyncio.run(run_async(clients, options, case, async_call))
    except NotImplementedError:
        raise
    except Exception as error:
        raised = error

    check_attempts(case, transport)
    check_sleeps(case, clock)
    expect = case["expect"]
    if "return" in expect:
        assert raised is None, f"expected a return, got {raised!r}"
        check_return(case, expect["return"], outcome, transport)
    else:
        assert raised is not None, f"expected {expect['raise']['error']}, got {outcome!r}"
        check_raise(case, expect["raise"], raised, transport)


async def run_async(
    clients: Clients,
    options: dict[str, Any],
    case: Json,
    call: Callable[[AsyncBrokersocket, Json], Awaitable[Any]],
) -> Any:
    client: AsyncBrokersocket = clients.asyncio(**options)
    async with client:
        return await call(client, case)


def check_attempts(case: Json, transport: Transport) -> None:
    expected = case["expect"]["attempts"]
    requests = transport.requests
    assert len(requests) == expected, f"{len(requests)} attempts, expected {expected}"
    if not requests:
        return
    spec = SUITE["calls"][case["call"]]
    first = requests[0]
    assert first.method == spec["method"]
    # A path from /v1/ is from the base URL (control calls); others are the account's.
    root = BASE_URL if spec["path"].startswith("/v1/") else f"{BASE_URL}/v1/accounts/{ACCOUNT}"
    assert str(first.url) == root + spec["path"]
    if "body" in spec:
        assert json.loads(first.content) == spec["body"]
    else:
        assert first.content == b""
    for request in requests[1:]:
        assert request.method == first.method
        assert request.url == first.url
        assert request.content == first.content
    keys = {request.headers.get("Idempotency-Key") for request in requests}
    if spec["keyed"]:
        assert len(keys) == 1, f"the key changed between attempts: {keys}"
        key = keys.pop()
        assert key is not None
        if "idempotency_key" in case:
            assert key == case["idempotency_key"]
        else:
            uuid.UUID(key)
    else:
        assert keys == {None}


def check_sleeps(case: Json, clock: FakeClock) -> None:
    expected = case["expect"].get("sleeps")
    if expected is None:
        return
    assert len(clock.sleeps) == len(expected), f"slept {clock.sleeps}"
    for slept, bounds in zip(clock.sleeps, expected, strict=True):
        assert slept >= bounds.get("min", 0.0)
        assert slept <= bounds.get("max", float("inf"))


def sent_key(transport: Transport) -> str | None:
    return transport.requests[0].headers.get("Idempotency-Key") if transport.requests else None


# Fields an MT4 account's trade server answer adds to `result`; TradeRequest has no attribute
# for them.
MT4_RESULT_FIELDS = ("mt4_error", "mt4_error_text", "remainder_ticket")


def check_return(case: Json, expected: Json, outcome: Any, transport: Transport) -> None:
    if "trade_request" in expected:
        fields = expected["trade_request"]
        assert isinstance(outcome, TradeRequest)
        for name, value in fields.items():
            if name == "kind":
                continue  # the TypeScript SDK's discriminator; Python checks `state`
            if name in MT4_RESULT_FIELDS:
                assert outcome.result[name] == value, name
                continue
            assert getattr(outcome, name) == value, name
        keyed = SUITE["calls"][case["call"]]["keyed"]
        assert outcome.idempotency_key == (sent_key(transport) if keyed else None)
    elif "bytes" in expected:
        assert outcome == base64.b64decode(expected["bytes"])
    elif "json" in expected:
        assert outcome == resolve(expected["json"])
    else:
        assert isinstance(outcome, dict)
        assert set(expected["json_has"]) <= set(cast(dict[str, Any], outcome))


def check_raise(case: Json, expected: Json, raised: BaseException, transport: Transport) -> None:
    name = expected["error"]
    if name == "ArgumentError":
        assert type(raised) is ValueError, repr(raised)
        return
    assert type(raised).__name__ == name, repr(raised)
    error: Any = raised
    if "code" in expected:
        assert error.code == expected["code"]
    if "status" in expected:
        assert error.status == expected["status"]
    if "retry_after" in expected:
        assert error.retry_after == expected["retry_after"]
    if "blocking" in expected:
        assert [b["request"] for b in error.blocking] == expected["blocking"]
    if "kill_switch" in expected:
        assert expected["kill_switch"].items() <= error.kill_switch.items()
    if isinstance(raised, OutcomeUnknown):
        assert raised.idempotency_key == sent_key(transport)
        if "cause" in expected:
            assert type(raised.cause).__name__ == expected["cause"], repr(raised.cause)
        if "cause_code" in expected:
            assert getattr(raised.cause, "code", None) == expected["cause_code"]
    if "idempotency_key" in expected:
        assert error.idempotency_key == expected["idempotency_key"]
