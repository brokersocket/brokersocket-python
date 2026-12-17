"""The price stream, sync and async, against a real WebSocket server on localhost."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest
from websockets.asyncio.server import ServerConnection

from brokersocket import (
    APIConnectionError,
    APIError,
    AsyncBrokersocket,
    AuthenticationError,
    Brokersocket,
    BrokersocketError,
    InvalidRequest,
    NotFound,
    RateLimited,
    Unavailable,
)
from brokersocket._stream import Backoff

from .fakes import ACCOUNT, API_KEY
from .stream_server import (
    Opened,
    Refuse,
    StreamServer,
    close,
    connected,
    receive,
    send,
    subscribed,
    tick,
)

KINDS = ["sync", "async"]
STREAM_PATH = f"/v1/accounts/{ACCOUNT}/prices/stream"

# What to do after an event: a stream method and its symbols ("close" takes none).
Action = tuple[str, list[str]]
React = Callable[[dict[str, Any]], list[Action]]


@pytest.fixture
def server() -> Iterator[StreamServer]:
    running = StreamServer().start()
    yield running
    running.stop()


@dataclass
class Run:
    events: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    error: BrokersocketError | None = None
    symbols: tuple[str, ...] = ()


def run(
    kind: str,
    server: StreamServer,
    symbols: list[str] | tuple[str, ...] = (),
    *,
    reconnect: bool = True,
    react: React = lambda event: [],
) -> Run:
    """Iterates a stream to its end, doing what `react` asks after each event. Waits before a
    reconnect are the shortest the jitter allows: 0.25 s at first."""
    result = Run()
    if kind == "sync":
        client = Brokersocket(API_KEY, base_url=server.url, _random=lambda: 0.0)
        stream = client.account(ACCOUNT).prices.stream(symbols, reconnect=reconnect)
        guard = threading.Timer(10, stream.close)  # a stuck test ends instead of hanging
        guard.start()
        try:
            with stream:
                for event in stream:
                    result.events.append(dict(event))
                    for name, names in react(dict(event)):
                        getattr(stream, name)(*([names] if name != "close" else []))
        except BrokersocketError as error:
            result.error = error
        finally:
            guard.cancel()
        result.symbols = stream.symbols
        return result

    async def main() -> None:
        client = AsyncBrokersocket(API_KEY, base_url=server.url, _random=lambda: 0.0)
        stream = client.account(ACCOUNT).prices.stream(symbols, reconnect=reconnect)
        try:
            async with stream:
                async for event in stream:
                    result.events.append(dict(event))
                    for name, names in react(dict(event)):
                        await getattr(stream, name)(*([names] if name != "close" else []))
        except BrokersocketError as error:
            result.error = error
        result.symbols = stream.symbols

    asyncio.run(asyncio.wait_for(main(), 10))
    return result


def types(result: Run) -> list[str]:
    return [event["type"] for event in result.events]


@pytest.mark.parametrize("kind", KINDS)
def test_a_stream_yields_each_message_and_sends_each_change(
    kind: str, server: StreamServer
) -> None:
    refused = {"type": "error", "code": "rate_limited", "message": "One change a second."}

    async def play(connection: ServerConnection, opened: Opened) -> None:
        await send(connection, connected(["EURUSD"], pending=["BTC/USD#"]))
        await send(connection, tick("EURUSD"))
        await send(connection, {"type": "status", "connected": False, "reason": "disconnected"})
        for _ in range(3):
            await receive(connection, opened)
            await send(connection, subscribed(["EURUSD"]))
        await send(connection, refused)
        await send(connection, tick("XAUUSD"))
        await close(connection, opened, 1000)

    server.script = [play]

    def react(event: dict[str, Any]) -> list[Action]:
        if event["type"] != "status":
            return []
        return [
            ("subscribe", ["GBPUSD", "GBPUSD"]),
            ("unsubscribe", ["EURUSD"]),
            ("set", ["XAUUSD", "US30+"]),
        ]

    result = run(kind, server, ["EURUSD", "BTC/USD#", "EURUSD"], react=react)

    assert result.error is None
    assert types(result) == [
        "connected", "tick", "status", "subscribed", "subscribed", "subscribed", "error", "tick",
    ]  # fmt: skip
    assert result.events[1]["bid"] == 1.08512
    assert result.events[6] == refused, "a refused change is a message, and the stream goes on"
    (opened,) = server.opened
    assert opened.path == f"{STREAM_PATH}?symbols=EURUSD,BTC%2FUSD%23"
    assert opened.headers["Authorization"] == f"Bearer {API_KEY}"
    assert API_KEY not in opened.path
    assert opened.headers["User-Agent"].startswith("brokersocket-python/")
    assert opened.received == [
        {"type": "subscribe", "symbols": ["GBPUSD"]},
        {"type": "unsubscribe", "symbols": ["EURUSD"]},
        {"type": "set", "symbols": ["XAUUSD", "US30+"]},
    ]
    assert result.symbols == ("XAUUSD", "US30+")


@pytest.mark.parametrize("kind", KINDS)
def test_4010_reconnects_at_once_and_1001_after_a_wait_asking_for_the_changed_set(
    kind: str, server: StreamServer
) -> None:
    async def moved(connection: ServerConnection, opened: Opened) -> None:
        await send(connection, connected(["EURUSD"]))
        await receive(connection, opened)
        await send(connection, subscribed(["EURUSD", "GBPUSD"]))
        await close(connection, opened, 4010, "account moved, reconnect")

    async def restarting(connection: ServerConnection, opened: Opened) -> None:
        await send(connection, connected(["EURUSD", "GBPUSD"]))
        await receive(connection, opened)
        await send(connection, subscribed(["GBPUSD"]))
        await close(connection, opened, 1001, "going away")

    async def last(connection: ServerConnection, opened: Opened) -> None:
        await send(connection, connected(["GBPUSD"]))
        await send(connection, tick("GBPUSD", 1.27311))
        await close(connection, opened, 1000)

    server.script = [moved, restarting, last]
    changes: list[Action] = [("subscribe", ["GBPUSD"]), ("unsubscribe", ["EURUSD"])]

    def react(event: dict[str, Any]) -> list[Action]:
        return [changes.pop(0)] if event["type"] == "connected" and changes else []

    result = run(kind, server, ["EURUSD"], react=react)

    assert result.error is None
    assert types(result) == [
        "connected", "subscribed", "connected", "subscribed", "connected", "tick",
    ]  # fmt: skip
    first, second, third = server.opened
    assert [first.query, second.query, third.query] == [
        "symbols=EURUSD",
        "symbols=EURUSD,GBPUSD",
        "symbols=GBPUSD",
    ]
    assert first.closed_at is not None
    assert second.closed_at is not None
    assert second.at - first.closed_at < 0.2, "4010 reconnects at once"
    assert third.at - second.closed_at >= 0.24, "1001 waits first (0.25 s at the least)"
    assert result.symbols == ("GBPUSD",)


@pytest.mark.parametrize("kind", KINDS)
def test_a_drop_without_a_close_and_a_503_refusal_are_reconnected(
    kind: str, server: StreamServer
) -> None:
    async def dropped(connection: ServerConnection, opened: Opened) -> None:
        await send(connection, connected([]))
        # The client's change proves it has read connected: an abort can discard unread data.
        await receive(connection, opened)
        connection.transport.abort()

    async def last(connection: ServerConnection, opened: Opened) -> None:
        await send(connection, connected(["EURUSD"]))
        await close(connection, opened, 1000)

    unavailable = {"error": "engine_unavailable", "message": "The account's host is away."}
    server.script = [dropped, Refuse(503, unavailable), last]
    changes: list[Action] = [("subscribe", ["EURUSD"])]

    def react(event: dict[str, Any]) -> list[Action]:
        return [changes.pop(0)] if event["type"] == "connected" and changes else []

    result = run(kind, server, react=react)

    assert result.error is None
    assert types(result) == ["connected", "connected"]
    assert server.opened[0].received == [{"type": "subscribe", "symbols": ["EURUSD"]}]
    assert [opened.query for opened in server.opened] == [
        None,
        "symbols=EURUSD",
        "symbols=EURUSD",
    ]
    first, second, third = server.opened
    assert first.closed_at is not None
    assert second.closed_at is not None
    assert second.at - first.closed_at >= 0.24, "a drop waits first"
    assert third.at - second.closed_at >= 0.24, "so does a 503"


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    ("code", "reason", "error_class"),
    [
        (4001, "api key revoked", AuthenticationError),
        (4004, "account removed", NotFound),
        (1009, "message too big", InvalidRequest),
    ],
)
def test_a_final_close_code_raises_and_never_reconnects(
    kind: str, code: int, reason: str, error_class: type[APIError], server: StreamServer
) -> None:
    async def play(connection: ServerConnection, opened: Opened) -> None:
        await send(connection, connected(["EURUSD"]))
        await close(connection, opened, code, reason)

    server.script = [play]

    result = run(kind, server, ["EURUSD"])

    assert types(result) == ["connected"]
    error = result.error
    assert isinstance(error, APIError)
    assert type(error) is error_class
    assert (error.status, error.message) == (code, reason)
    assert len(server.opened) == 1


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    ("status", "code", "error_class"),
    [
        (400, "too_many_symbols", InvalidRequest),
        (401, "invalid_api_key", AuthenticationError),
        (404, "no_such_account", NotFound),
        (429, "too_many_streams", RateLimited),
    ],
)
def test_a_refusal_before_the_stream_opens_raises_and_never_reconnects(
    kind: str, status: int, code: str, error_class: type[APIError], server: StreamServer
) -> None:
    body = {"error": code, "message": "Refused."}
    server.script = [Refuse(status, body, {"Retry-After": "7"})]

    result = run(kind, server, ["EURUSD"])

    assert result.events == []
    error = result.error
    assert isinstance(error, APIError)
    assert type(error) is error_class
    assert (error.status, error.code, error.body) == (status, code, body)
    if isinstance(error, RateLimited):
        assert error.retry_after == 7
    assert API_KEY not in f"{error} {error!r}"
    assert len(server.opened) == 1


@pytest.mark.parametrize("kind", KINDS)
def test_a_redirect_is_not_followed(kind: str, server: StreamServer) -> None:
    server.script = [Refuse(307, None, {"Location": "/elsewhere"})]

    result = run(kind, server)

    assert type(result.error) is APIError
    assert result.error.status == 307
    assert [opened.path for opened in server.opened] == [STREAM_PATH]


@pytest.mark.parametrize("kind", KINDS)
def test_without_reconnect_a_drop_raises(kind: str, server: StreamServer) -> None:
    async def play(connection: ServerConnection, opened: Opened) -> None:
        await send(connection, connected([]))
        await close(connection, opened, 1012, "engine unavailable, reconnect")

    server.script = [play]

    result = run(kind, server, reconnect=False)

    assert types(result) == ["connected"]
    assert type(result.error) is APIConnectionError
    assert str(result.error) == (
        "The price stream closed with code 1012: engine unavailable, reconnect."
    )
    assert len(server.opened) == 1


@pytest.mark.parametrize("kind", KINDS)
def test_without_reconnect_a_503_refusal_raises(kind: str, server: StreamServer) -> None:
    server.script = [Refuse(503, {"error": "account_stopped", "message": "Stopped."})]

    result = run(kind, server, reconnect=False)

    assert type(result.error) is Unavailable
    assert result.error.code == "account_stopped"
    assert len(server.opened) == 1


@pytest.mark.parametrize("kind", KINDS)
def test_a_set_too_long_for_the_query_is_sent_once_the_stream_opens(
    kind: str, server: StreamServer
) -> None:
    # 50 names of 15 three-byte characters: 45 bytes each, 135 once percent-encoded.
    names = [f"{index:02d}" + "€" * 13 for index in range(50)]

    async def play(connection: ServerConnection, opened: Opened) -> None:
        await send(connection, connected([]))
        message = await receive(connection, opened)
        await send(connection, subscribed(message["symbols"]))
        await close(connection, opened, 1000)

    server.script = [play]

    result = run(kind, server, names)

    assert types(result) == ["connected", "subscribed"]
    (opened,) = server.opened
    assert opened.query is None
    assert opened.received == [{"type": "set", "symbols": names}]


@pytest.mark.parametrize("kind", KINDS)
def test_close_ends_the_stream_with_1000(kind: str, server: StreamServer) -> None:
    async def play(connection: ServerConnection, opened: Opened) -> None:
        await send(connection, connected(["EURUSD"]))
        for bid in (1.08512, 1.08513, 1.08514):  # sent together, so the last two are buffered
            await send(connection, tick("EURUSD", bid))

    server.script = [play]

    def react(event: dict[str, Any]) -> list[Action]:
        return [("close", [])] if event["type"] == "tick" else []

    result = run(kind, server, ["EURUSD"], react=react)

    assert result.error is None
    assert types(result) == ["connected", "tick"], "no tick is yielded after close()"
    (opened,) = server.opened
    assert opened.finished.wait(5)
    assert opened.close_code == 1000


@dataclass
class Opening:
    """Set by the server's play once it has the stream, and by the test once it has acted."""

    started: threading.Event = field(default_factory=threading.Event)
    acted: threading.Event = field(default_factory=threading.Event)


def iterate_while_opening(
    kind: str, server: StreamServer, opening: Opening, symbols: list[str], act: list[Action]
) -> list[dict[str, Any]]:
    """Iterates a stream to its end while another thread (sync) or task (async) does `act` once
    the server's play has started, before the stream's first message."""
    if kind == "sync":
        client = Brokersocket(API_KEY, base_url=server.url, _random=lambda: 0.0)
        stream = client.account(ACCOUNT).prices.stream(symbols)

        def acting() -> None:
            opening.started.wait(5)
            for name, names in act:
                getattr(stream, name)(*([names] if name != "close" else []))
            opening.acted.set()

        helper = threading.Thread(target=acting)
        helper.start()
        guard = threading.Timer(10, stream.close)  # a stuck test ends instead of hanging
        guard.start()
        try:
            with stream:
                events = [dict(event) for event in stream]
        finally:
            guard.cancel()
        helper.join(5)
        return events

    async def main() -> list[dict[str, Any]]:
        client = AsyncBrokersocket(API_KEY, base_url=server.url, _random=lambda: 0.0)
        stream = client.account(ACCOUNT).prices.stream(symbols)

        async def acting() -> None:
            await asyncio.to_thread(opening.started.wait, 5)
            for name, names in act:
                await getattr(stream, name)(*([names] if name != "close" else []))
            opening.acted.set()

        helper = asyncio.create_task(acting())
        async with stream:
            events = [dict(event) async for event in stream]
        await helper
        return events

    return asyncio.run(asyncio.wait_for(main(), 10))


@pytest.mark.parametrize("kind", KINDS)
def test_changes_before_connected_are_sent_as_one_set_after_it(
    kind: str, server: StreamServer
) -> None:
    opening = Opening()
    early: list[Any] = []

    async def play(connection: ServerConnection, opened: Opened) -> None:
        opening.started.set()
        await asyncio.to_thread(opening.acted.wait, 5)
        with contextlib.suppress(asyncio.TimeoutError):  # give an early change time to arrive
            early.append(await asyncio.wait_for(connection.recv(), 0.3))
        await send(connection, connected(["EURUSD"]))
        message = await receive(connection, opened)
        await send(connection, subscribed(message["symbols"]))
        with contextlib.suppress(asyncio.TimeoutError):  # and a second set
            await asyncio.wait_for(receive(connection, opened), 0.3)
        await close(connection, opened, 1000)

    server.script = [play]
    changes: list[Action] = [
        ("subscribe", ["GBPUSD"]),
        ("unsubscribe", ["EURUSD"]),
        ("subscribe", ["XAUUSD"]),
    ]

    events = iterate_while_opening(kind, server, opening, ["EURUSD"], changes)

    assert [event["type"] for event in events] == ["connected", "subscribed"]
    assert early == [], "nothing is sent before connected"
    (opened,) = server.opened
    assert opened.query == "symbols=EURUSD"
    assert opened.received == [{"type": "set", "symbols": ["GBPUSD", "XAUUSD"]}]


@pytest.mark.parametrize("kind", KINDS)
def test_close_before_connected_ends_the_stream(kind: str, server: StreamServer) -> None:
    opening = Opening()

    async def play(connection: ServerConnection, opened: Opened) -> None:
        opening.started.set()
        await connection.wait_closed()

    server.script = [play]

    events = iterate_while_opening(kind, server, opening, ["EURUSD"], [("close", [])])

    assert events == []
    (opened,) = server.opened
    assert opened.finished.wait(5)
    assert opened.close_code == 1000
    assert opened.received == []


TOO_MANY = [f"S{index}" for index in range(51)]


@pytest.mark.parametrize("kind", KINDS)
def test_an_unsubscribe_past_50_symbols_is_refused_and_sends_nothing(
    kind: str, server: StreamServer
) -> None:
    async def play(connection: ServerConnection, opened: Opened) -> None:
        await send(connection, connected(["S0"]))
        await receive(connection, opened)  # anything sent, until the client closes

    server.script = [play]

    def react(event: dict[str, Any]) -> list[Action]:
        return [("unsubscribe", TOO_MANY)] if event["type"] == "connected" else []

    result = run(kind, server, ["S0"], react=react)

    assert isinstance(result.error, InvalidRequest)
    assert result.symbols == ("S0",)
    (opened,) = server.opened
    assert opened.finished.wait(5)
    assert opened.received == []


@pytest.mark.parametrize(
    "symbols",
    [
        "EURUSD",
        [""],
        ["X" * 65],
        ["€" * 22],  # 66 bytes
        ["EUR,USD"],
        ["EUR\nUSD"],
        ["EUR\x7fUSD"],
        [" EURUSD"],
        ["EURUSD "],
        ["\ud800"],
        [1],
        TOO_MANY,
    ],
    ids=repr,
)
def test_a_bad_symbol_list_is_refused_before_connecting(symbols: Any) -> None:
    client = Brokersocket(API_KEY, base_url="http://127.0.0.1:9")

    with pytest.raises(InvalidRequest) as refused:
        client.account(ACCOUNT).prices.stream(symbols)

    assert (refused.value.status, refused.value.code) == (400, "invalid_request")


def test_a_change_past_50_symbols_is_refused_and_changes_nothing() -> None:
    client = Brokersocket(API_KEY, base_url="http://127.0.0.1:9")
    names = TOO_MANY[:50]
    stream = client.account(ACCOUNT).prices.stream(names + names[:3])

    with pytest.raises(InvalidRequest):
        stream.subscribe(["NEW"])
    stream.subscribe(names[:10])  # already watched: no change
    with pytest.raises(InvalidRequest):
        stream.set(["EUR,USD"])

    assert stream.symbols == tuple(names)
    stream.set([])
    assert stream.symbols == ()


def test_async_changes_are_checked_the_same_way() -> None:
    async def main() -> None:
        client = AsyncBrokersocket(API_KEY, base_url="http://127.0.0.1:9")
        stream = client.account(ACCOUNT).prices.stream(TOO_MANY[:50])
        with pytest.raises(InvalidRequest):
            await stream.subscribe(["NEW"])
        await stream.unsubscribe(["S0", "NOT_WATCHED"])
        assert stream.symbols == tuple(TOO_MANY[1:50])
        await stream.close()

    asyncio.run(main())


def test_the_waits_double_to_30_s_however_long_the_outage_and_start_over_after_reset() -> None:
    backoff = Backoff(lambda: 1.0)  # the longest each wait can be

    waits = [backoff.next() for _ in range(1500)]  # about 12 hours of reconnects

    assert waits[:8] == [0.5, 1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 30.0]
    assert set(waits[6:]) == {30.0}
    backoff.reset()
    assert backoff.next() == 0.5


@pytest.mark.parametrize(
    ("base_url", "url"),
    [
        ("https://api.brokersocket.com", f"wss://api.brokersocket.com{STREAM_PATH}"),
        ("http://127.0.0.1:8080/", f"ws://127.0.0.1:8080{STREAM_PATH}"),
    ],
)
def test_the_stream_url_comes_from_base_url(base_url: str, url: str) -> None:
    stream = Brokersocket(API_KEY, base_url=base_url).account(ACCOUNT).prices.stream()

    assert repr(stream) == f"PriceStream({url!r}, symbols=())"
    assert API_KEY not in repr(stream)


@pytest.mark.parametrize("kind", KINDS)
def test_the_key_stays_out_of_websockets_debug_log(
    kind: str, server: StreamServer, caplog: pytest.LogCaptureFixture
) -> None:
    async def play(connection: ServerConnection, opened: Opened) -> None:
        await send(connection, connected([]))
        await close(connection, opened, 1000)

    server.script = [play]
    caplog.set_level(logging.DEBUG, logger="websockets")

    result = run(kind, server)

    assert types(result) == ["connected"]
    client_lines = [r.getMessage() for r in caplog.records if r.name == "websockets.client"]
    assert [line for line in client_lines if API_KEY in line] == []
    server_lines = [r.getMessage() for r in caplog.records if r.name == "websockets.server"]
    assert any(API_KEY in line for line in server_lines), "the server logs headers at DEBUG"
