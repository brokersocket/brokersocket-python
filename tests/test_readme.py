"""Every Python example in README.md runs as written, against a fake API at the HTTP transport."""

from __future__ import annotations

import hashlib
import io
import json
import re
import time
from collections.abc import Iterator
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any

import httpx
import pytest
from websockets.asyncio.server import ServerConnection

import brokersocket._http
from brokersocket._generated.operations import OPERATIONS

from .fakes import API_KEY, PARTNER_KEY
from .stream_server import (
    Opened,
    StreamServer,
    close,
    connected,
    receive,
    send,
    subscribed,
    tick,
)

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "spec"
EXAMPLES = re.findall(r"```python\n(.*?)```", (ROOT / "README.md").read_text(), re.DOTALL)
# The price stream's examples run against a WebSocket server instead (see the end).
STREAMING = [example for example in EXAMPLES if ".prices.stream(" in example]
CALLING = [example for example in EXAMPLES if example not in STREAMING]
# The account calls' paths, up to the operation's own part.
ACCOUNT_PREFIX = re.compile(r"^/v1/accounts/[^/]+")


def documented_answer(request: httpx.Request, api: FakeAPI) -> httpx.Response:
    """The first 200 or 202 example the document gives for the operation the request names, or
    the body `api.answers` sets for it.

    With platform "mt4" or "ctrader", the account says so and its symbols have the filling modes
    that platform lists: none on MT4, only "ioc" on cTrader.
    """
    platform = api.platform
    path = request.url.path
    if ACCOUNT_PREFIX.match(path):
        path = ACCOUNT_PREFIX.sub("", path) or "/"
    for operation in OPERATIONS:
        pattern = re.sub(r"\{[a-z_]+\}", "[^/]+", operation.path)
        if operation.method == request.method and re.fullmatch(pattern, path):
            if operation.id in api.answers:
                return httpx.Response(200, json=api.answers[operation.id])
            if operation.id == "read_hosted_ea_data_file":
                # The one answer that isn't JSON: a file's bytes.
                return httpx.Response(200, content=b"symbol,level\nEURUSD,1.0850\n")
            examples = documented(operation.id)
            status = "200" if "200" in examples else "202"
            body = next(iter(examples[status].values()))
            if platform != "mt5" and operation.id == "account":
                body = {**body, "platform": platform}
            if platform != "mt5" and operation.id == "symbol":
                body = {**body, "filling_modes": FILLING_MODES[platform]}
            return httpx.Response(int(status), json=body)
    return httpx.Response(404, json={"error": "no_such_account", "message": "Not found."})


PROGRAM = b"MZ\x90\x00 a compiled program \xff\xfe"
DOWNLOAD_URL = "https://compile.brokersocket.com/d/0c6f1b9e5a7d4238"
SOURCE = b"void OnTick() { int lots = 0.5; }\n"
COMPILED = {
    "status": "compiled",
    "file": "TrendBot.ex5",
    "entry_file": "TrendBot.mq5",
    "errors": 0,
    "warnings": 1,
    "diagnostics": [
        {
            "file": "TrendBot.mq5",
            "line": 1,
            "column": 28,
            "severity": "warning",
            "code": 43,
            "message": "possible loss of data due to type conversion from 'double' to 'int'",
        }
    ],
    "compile_ms": 1240,
    "dll_import": False,
    "size": len(PROGRAM),
    "sha256": hashlib.sha256(PROGRAM).hexdigest(),
    "download_url": DOWNLOAD_URL,
    "expires_at": "2026-12-26T14:05:00Z",
}


def service_answer(request: httpx.Request) -> httpx.Response:
    """The compile and upload services, which the document doesn't have. Each takes the grant the
    document's example gives for it and the download takes no credential; none gets the API key."""
    content = b"".join(request.stream)  # type: ignore[arg-type]
    assert API_KEY not in str(request.url)
    assert API_KEY not in str(request.headers.multi_items())
    assert API_KEY.encode() not in content
    sent = (request.method, str(request.url))
    credential = request.headers.get("Authorization")

    compile_grant = documented("create_ea_compile_url")["200"]["mt5"]
    if sent == ("POST", compile_grant["compile_url"]):
        assert credential == f"Bearer {compile_grant['grant']}"
        assert SOURCE in content
        return httpx.Response(200, json=COMPILED)
    if sent == ("GET", DOWNLOAD_URL):
        assert credential is None
        return httpx.Response(200, content=PROGRAM)
    upload = documented("create_ea_upload_url")["200"]["grants"]
    assert sent == ("PUT", f"{upload['url']}/v1/files")
    assert credential == f"Bearer {upload['files'][0]['grant']}"
    return httpx.Response(
        200, json={"status": "clean", "sha256": hashlib.sha256(content).hexdigest()}
    )


FILLING_MODES = {"mt4": [], "ctrader": ["ioc"]}

PARTNER_ACCOUNT = {
    "account_id": "acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f",
    "platform": "mt5",
    "region": "london",
    "server": "Broker-Live",
    "login": "510293",
    "external_user_id": "usr_9481a",
    "external_account_id": "acct_4421",
    "label": "Primary Live",
    "status": "starting",
    "status_reason": None,
    "status_detail": None,
    "read_only": None,
    "trade_allowed": None,
    "trade_disabled_reason": None,
    "last_heartbeat_at": None,
    "created_at": "2026-12-27T21:50:02.114Z",
    "updated_at": "2026-12-27T21:50:02.114Z",
}


def partner_answer(request: httpx.Request) -> httpx.Response:
    """The Partner API's answers for the README's partner example."""
    if request.method == "POST" and request.url.path == "/v1/accounts":
        return httpx.Response(202, json=PARTNER_ACCOUNT)
    if request.method == "GET" and request.url.path == "/v1/accounts":
        return httpx.Response(200, json={"accounts": [PARTNER_ACCOUNT], "next_cursor": None})
    return httpx.Response(404, json={"error": "not_found", "message": "Not found."})


def documented(operation_id: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{operation_id}.json").read_text())


class FakeAPI:
    def __init__(self) -> None:
        self.sent: list[httpx.Request] = []
        # When set, every trade call's answer is lost after the request was written.
        self.lose_trades = False
        self.platform = "mt5"
        # Bodies that replace the document's example, by operation id.
        self.answers: dict[str, Any] = {}


@pytest.fixture
def fake_api(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeAPI:
    api = FakeAPI()

    def handle(_: object, request: httpx.Request) -> httpx.Response:
        if request.url.host in ("compile.brokersocket.com", "uploads.brokersocket.com"):
            return service_answer(request)
        if request.url.host == "partners.brokersocket.com":
            assert request.headers["Authorization"] == f"Bearer {PARTNER_KEY}"
            api.sent.append(request)
            for _ in request.stream:  # type: ignore[union-attr]
                pass
            return partner_answer(request)
        assert request.url.host == "api.brokersocket.com"
        assert request.headers["Authorization"] == f"Bearer {API_KEY}"
        api.sent.append(request)
        for _ in request.stream:  # type: ignore[union-attr]  (sent, as a real transport would)
            pass
        if api.lose_trades and "Idempotency-Key" in request.headers:
            raise httpx.ReadError("connection reset")
        return documented_answer(request, api)

    async def handle_async(_: object, request: httpx.Request) -> httpx.Response:
        return handle(_, request)

    (tmp_path / "TrendBot.mq5").write_bytes(SOURCE)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BROKERSOCKET_API_KEY", API_KEY)
    monkeypatch.setenv("BROKERSOCKET_PARTNER_KEY", PARTNER_KEY)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle_async)
    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    return api


def test_the_readme_has_examples() -> None:
    assert len(EXAMPLES) >= 5


@pytest.mark.parametrize("source", CALLING, ids=[f"example-{i}" for i in range(len(CALLING))])
def test_example_runs(source: str, fake_api: FakeAPI) -> None:
    output = io.StringIO()
    with redirect_stdout(output):
        exec(compile(source, "README.md", "exec"), {"__name__": "__main__"})
    assert fake_api.sent, "the example made no call"
    assert output.getvalue(), "the example printed nothing"


TRADING = [example for example in EXAMPLES if "acct.orders.place(" in example]


@pytest.mark.parametrize("platform", ["mt5", "mt4", "ctrader"])
@pytest.mark.parametrize("source", TRADING, ids=[f"trading-{i}" for i in range(len(TRADING))])
def test_trading_examples_leave_type_filling_to_the_symbol(
    source: str, platform: str, fake_api: FakeAPI
) -> None:
    fake_api.platform = platform

    with redirect_stdout(io.StringIO()):
        exec(compile(source, "README.md", "exec"), {"__name__": "__main__"})

    trades = [request for request in fake_api.sent if request.method == "POST"]
    assert trades, "the example traded"
    assert [r.url.path for r in trades if "type_filling" in json.loads(r.content)] == []


JOURNAL = next(example for example in EXAMPLES if "orders.jsonl" in example)


def journal_after(fake_api: FakeAPI) -> list[dict[str, Any]]:
    with redirect_stdout(io.StringIO()):
        exec(compile(JOURNAL, "README.md", "exec"), {"__name__": "__main__"})
    return [json.loads(line) for line in Path("orders.jsonl").read_text().splitlines()]


def test_the_journal_example_resolves_a_settled_order(fake_api: FakeAPI) -> None:
    opened, resolved = journal_after(fake_api)

    assert resolved["key"] == opened["key"]
    assert resolved["state"] == "completed"


def test_the_journal_example_keeps_an_unknown_outcome_open(fake_api: FakeAPI) -> None:
    fake_api.lose_trades = True

    (opened,) = journal_after(fake_api)

    trades = [request for request in fake_api.sent if request.method == "POST"]
    assert trades, "the order was attempted"
    assert {request.headers["Idempotency-Key"] for request in trades} == {opened["key"]}


def test_the_call_tables_name_every_operation_in_the_api_document() -> None:
    readme = (ROOT / "README.md").read_text()
    tables = readme[readme.index("## Every call") : readme.index("## Closing everything")]
    named = {operation.id: README_METHODS.get(operation.id) for operation in OPERATIONS}

    assert sorted(README_METHODS) == sorted(named)
    assert [name for name, method in named.items() if f"`{method}" not in tables] == []
    assert f"all {len(OPERATIONS)} operations" in tables


# Each operation in the API document, and the method the README's call tables name for it. A new
# operation fails the test above until the README lists it.
README_METHODS = {
    "account": "acct.get()",
    "pending_orders": "acct.orders.list()",
    "place_order": "acct.orders.place(",
    "check_order": "acct.orders.check(",
    "modify_order": "acct.orders.modify(",
    "cancel_order": "acct.orders.cancel(",
    "positions": "acct.positions.list()",
    "close_all_positions": "acct.positions.close_all(",
    "set_position_levels": "acct.positions.set_levels(",
    "close_position": "acct.positions.close(",
    "close_by": "acct.positions.close_by(",
    "request": "acct.requests.get(",
    "symbols": "acct.symbols.list()",
    "symbol": "acct.symbols.get(",
    "tick": "acct.symbols.tick(",
    "bars": "acct.symbols.bars(",
    "history_deals": "acct.history.deals(",
    "history_orders": "acct.history.orders(",
    "kill_switch": "acct.kill_switch.get()",
    "engage_kill_switch": "acct.kill_switch.engage(",
    "lift_kill_switch": "acct.kill_switch.lift()",
    "list_copiers": "client.copiers.list()",
    "create_copier": "client.copiers.create(",
    "preview_copier": "client.copiers.preview(",
    "copier": "client.copiers.get(",
    "update_copier": "client.copiers.update(",
    "delete_copier": "client.copiers.delete(",
    "engage_copier_kill_switch": "client.copiers.engage_kill_switch(",
    "lift_copier_kill_switch": "client.copiers.lift_kill_switch(",
    "add_follower": "client.copiers.add_follower(",
    "change_follower": "client.copiers.change_follower(",
    "remove_follower": "client.copiers.remove_follower(",
    "follower_symbols": "client.copiers.follower_symbols(",
    "put_follower_symbols": "client.copiers.put_follower_symbols(",
    "rescan_follower_symbols": "client.copiers.rescan_follower_symbols(",
    "copier_status": "client.copiers.status(",
    "copy_traces": "client.copiers.traces(",
    "copy_trace": "client.copiers.trace(",
    "copier_scorecard": "client.copiers.scorecard(",
    "list_webhooks": "client.webhooks.list()",
    "create_webhook": "client.webhooks.create(",
    "webhook": "client.webhooks.get(",
    "update_webhook": "client.webhooks.update(",
    "delete_webhook": "client.webhooks.delete(",
    "rotate_webhook_secret": "client.webhooks.rotate_secret(",
    "pause_webhook": "client.webhooks.pause(",
    "resume_webhook": "client.webhooks.resume(",
    "test_webhook": "client.webhooks.test(",
    "webhook_deliveries": "client.webhooks.deliveries(",
    "webhook_delivery": "client.webhooks.delivery(",
    "replay_webhook_delivery": "client.webhooks.replay_delivery(",
    "retry_webhook_delivery": "client.webhooks.retry_delivery(",
    "list_rules": "client.rules.list(",
    "create_rule": "client.rules.create(",
    "preview_rule": "client.rules.preview(",
    "rule_status": "client.rules.status(",
    "rule": "client.rules.get(",
    "update_rule": "client.rules.update(",
    "delete_rule": "client.rules.delete(",
    "lift_rule_lock": "client.rules.lift_lock(",
    "list_rule_presets": "client.rules.presets(",
    "apply_rule_preset": "client.rules.apply_preset(",
    "clone_rules": "client.rules.clone(",
    "list_rule_executions": "client.rules.executions(",
    "rule_execution": "client.rules.execution(",
    "list_journal_trades": "client.journal.trades(",
    "journal_trade": "client.journal.trade(",
    "update_journal_trade": "client.journal.update_trade(",
    "journal_stats": "client.journal.stats(",
    "list_journal_playbooks": "client.journal.playbooks(",
    "list_journal_tags": "client.journal.tags(",
    "journal_day": "client.journal.day(",
    "update_journal_day": "client.journal.update_day(",
    "list_hosted_eas": "client.hosted_eas.list(",
    "get_hosted_ea": "client.hosted_eas.get(",
    "get_hosted_ea_logs": "client.hosted_eas.logs(",
    "create_ea_compile_url": "client.hosted_eas.create_compile_url(",
    "create_ea_upload_url": "client.hosted_eas.create_upload_url(",
    "attach_hosted_ea": "client.hosted_eas.attach(",
    "replace_hosted_ea": "client.hosted_eas.replace(",
    "rollback_hosted_ea": "client.hosted_eas.rollback(",
    "update_hosted_ea_urls": "client.hosted_eas.update_urls(",
    "delete_hosted_ea": "client.hosted_eas.delete(",
    "attach_hosted_ea_chart": "client.hosted_eas.attach_chart(",
    "update_hosted_ea_chart": "client.hosted_eas.update_chart(",
    "delete_hosted_ea_chart": "client.hosted_eas.delete_chart(",
    "update_hosted_ea_auto_trading": "client.hosted_eas.update_auto_trading(",
    "control_hosted_ea": "client.hosted_eas.control(",
    "list_hosted_ea_data_files": "client.hosted_eas.data_files(",
    "commit_hosted_ea_data_file": "client.hosted_eas.commit_data_file(",
    "read_hosted_ea_data_file": "client.hosted_eas.read_data_file(",
    "delete_hosted_ea_data_file": "client.hosted_eas.delete_data_file(",
}


QUICKSTART = next(example for example in EXAMPLES if "acct.positions.close(" in example)
ORDER = 881402311


def filled(position: int) -> dict[str, Any]:
    """The document's completed market order, with the position ticket the result gives."""
    body = documented("place_order")["200"]["done"]
    return {**body, "result": {**body["result"], "order": ORDER, "position": position}}


def open_position(ticket: int) -> dict[str, Any]:
    return {
        **documented("positions")["200"]["positions"][0],
        "ticket": ticket,
        "identifier": ticket,
    }


def closed_by_quickstart(fake_api: FakeAPI) -> list[str]:
    with redirect_stdout(io.StringIO()):
        exec(compile(QUICKSTART, "README.md", "exec"), {"__name__": "__main__"})
    return [
        request.url.path.split("/")[-2]
        for request in fake_api.sent
        if request.method == "POST" and request.url.path.endswith("/close")
    ]


@pytest.mark.parametrize(
    ("platform", "result_position", "open_tickets", "closed"),
    [
        # MT5 gives no position ticket: a hedging position takes its opening order's ticket.
        ("mt5", 0, [ORDER - 7, ORDER], [str(ORDER)]),
        ("mt4", 0, [ORDER, ORDER + 3], [str(ORDER)]),
        # cTrader's position ids aren't its order ids: only result["position"] names the position.
        ("ctrader", 512340001, [512339876, ORDER, 512340001], ["512340001"]),
        ("ctrader", 0, [512339876, ORDER], []),
    ],
)
def test_the_quickstart_closes_only_the_position_its_order_opened(
    platform: str,
    result_position: int,
    open_tickets: list[int],
    closed: list[str],
    fake_api: FakeAPI,
) -> None:
    fake_api.platform = platform
    fake_api.answers["place_order"] = filled(result_position)
    fake_api.answers["positions"] = [open_position(ticket) for ticket in open_tickets]

    assert closed_by_quickstart(fake_api) == closed


@pytest.mark.parametrize(
    ("trade_mode", "margin_mode"), [("real", "hedging"), ("demo", "netting"), ("demo", None)]
)
def test_the_quickstart_refuses_a_live_or_netting_account_and_sends_nothing(
    trade_mode: str, margin_mode: str | None, fake_api: FakeAPI
) -> None:
    account = documented("account")["200"]["connected"]
    fake_api.answers["account"] = {**account, "trade_mode": trade_mode, "margin_mode": margin_mode}

    with pytest.raises(SystemExit), redirect_stdout(io.StringIO()):
        exec(compile(QUICKSTART, "README.md", "exec"), {"__name__": "__main__"})

    assert [request.method for request in fake_api.sent] == ["GET"]


FLATTEN = next(example for example in EXAMPLES if "cancel_pending=True" in example)


def test_the_flatten_example_sends_one_keyed_flatten_on_a_demo_account(fake_api: FakeAPI) -> None:
    fake_api.answers["close_all_positions"] = documented("close_all_positions")["200"]["flattened"]

    output = io.StringIO()
    with redirect_stdout(output):
        exec(compile(FLATTEN, "README.md", "exec"), {"__name__": "__main__"})

    (flatten,) = [request for request in fake_api.sent if request.method == "POST"]
    assert flatten.url.path.endswith("/positions/close-all")
    assert json.loads(flatten.content)["cancel_pending"] is True
    assert flatten.headers["Idempotency-Key"]
    assert output.getvalue().startswith("flat:")


@pytest.mark.parametrize("trade_mode", ["real", "contest", None])
def test_the_flatten_example_refuses_any_account_but_a_demo_and_sends_nothing(
    trade_mode: str | None, fake_api: FakeAPI
) -> None:
    account = documented("account")["200"]["connected"]
    fake_api.answers["account"] = {**account, "trade_mode": trade_mode}

    with pytest.raises(SystemExit), redirect_stdout(io.StringIO()):
        exec(compile(FLATTEN, "README.md", "exec"), {"__name__": "__main__"})

    assert [request.method for request in fake_api.sent] == ["GET"]


@pytest.fixture
def stream_server(monkeypatch: pytest.MonkeyPatch) -> Iterator[StreamServer]:
    """A WebSocket server on localhost that the README's clients connect to by default."""
    server = StreamServer().start()
    monkeypatch.setenv("BROKERSOCKET_API_KEY", API_KEY)
    monkeypatch.setattr(brokersocket._http, "DEFAULT_BASE_URL", server.url)
    yield server
    server.stop()


def run_streaming(source: str) -> str:
    output = io.StringIO()
    with redirect_stdout(output):
        exec(compile(source, "README.md", "exec"), {"__name__": "__main__"})
    return output.getvalue()


def test_the_readme_has_a_sync_and_an_async_streaming_example() -> None:
    assert len(STREAMING) == 2
    assert "async for event in stream" in STREAMING[1]


def test_the_sync_streaming_example_prints_each_message(stream_server: StreamServer) -> None:
    async def play(connection: ServerConnection, opened: Opened) -> None:
        await send(connection, {**connected(["EURUSD"]), "unknown": ["XAUUSD"]})
        await send(connection, tick("EURUSD"))
        await send(connection, {"type": "status", "connected": False, "reason": "disconnected"})
        await send(connection, {"type": "error", "code": "rate_limited", "message": "Slow down."})
        await close(connection, opened, 1000)

    stream_server.script = [play]

    printed = run_streaming(STREAMING[0])

    assert printed.splitlines() == [
        "watching ['EURUSD'] unknown ['XAUUSD']",
        "EURUSD 1.08512 1.08524 1794067825114",
        "broker disconnected",
        "change refused: rate_limited Slow down.",
    ]
    (opened,) = stream_server.opened
    assert opened.query == "symbols=EURUSD,XAUUSD"


def test_the_async_streaming_example_subscribes_and_closes(stream_server: StreamServer) -> None:
    async def play(connection: ServerConnection, opened: Opened) -> None:
        await send(connection, connected(["EURUSD"]))
        await receive(connection, opened)
        await send(connection, subscribed(["EURUSD", "GBPUSD"]))
        for _ in range(100):
            await send(connection, tick("GBPUSD", 1.27311))

    stream_server.script = [play]

    printed = run_streaming(STREAMING[1])

    assert printed.splitlines()[-1] == "GBPUSD 1.27311 1.27323"
    assert len(printed.splitlines()) == 100
    (opened,) = stream_server.opened
    assert opened.received == [{"type": "subscribe", "symbols": ["GBPUSD"]}]
    assert opened.finished.wait(5)
    assert opened.close_code == 1000
