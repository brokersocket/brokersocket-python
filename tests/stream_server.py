"""A real WebSocket server on localhost that plays the price stream's side, one script step per
connection: refuse the opening request with an HTTP answer, or open and run a coroutine."""

from __future__ import annotations

import asyncio
import contextlib
import http
import json
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Request, Response


@dataclass
class Refuse:
    """Answer the opening request with this status, JSON body and headers."""

    status: int
    body: dict[str, Any] | None = None
    headers: dict[str, str] = field(default_factory=dict[str, str])


@dataclass
class Opened:
    """One opening request, and what happened on its connection."""

    path: str
    headers: Headers
    at: float
    received: list[Any] = field(default_factory=list[Any])
    closed_at: float | None = None
    close_code: int | None = None
    # Set once the connection has closed and `close_code` is known.
    finished: threading.Event = field(default_factory=threading.Event)

    @property
    def query(self) -> str | None:
        return self.path.split("?", 1)[1] if "?" in self.path else None


Play = Callable[[ServerConnection, Opened], Awaitable[None]]


class StreamServer:
    def __init__(self) -> None:
        self.script: list[Refuse | Play] = []
        self.opened: list[Opened] = []
        self._by_connection: dict[int, tuple[Opened, Refuse | Play]] = {}
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._stop: asyncio.Event | None = None
        self._server: Server | None = None
        self._thread = threading.Thread(target=self._loop.run_until_complete, args=(self._run(),))

    @property
    def url(self) -> str:
        assert self._server is not None
        port = next(iter(self._server.sockets)).getsockname()[1]
        return f"http://127.0.0.1:{port}"

    def start(self) -> StreamServer:
        self._thread.start()
        self._ready.wait(5)
        return self

    def stop(self) -> None:
        assert self._stop is not None
        self._loop.call_soon_threadsafe(self._stop.set)
        self._thread.join(5)
        self._loop.close()

    async def _run(self) -> None:
        self._stop = asyncio.Event()
        async with serve(self._handle, "127.0.0.1", 0, process_request=self._request) as server:
            self._server = server
            self._ready.set()
            await self._stop.wait()

    def _request(self, connection: ServerConnection, request: Request) -> Response | None:
        opened = Opened(path=request.path, headers=request.headers, at=time.monotonic())
        self.opened.append(opened)
        assert len(self.opened) <= len(self.script), f"unscripted connection {request.path}"
        step = self.script[len(self.opened) - 1]
        self._by_connection[id(connection)] = (opened, step)
        if isinstance(step, Refuse):
            opened.closed_at = time.monotonic()
            body = json.dumps(step.body).encode() if step.body is not None else b""
            status = http.HTTPStatus(step.status)
            headers = Headers(
                {
                    "Content-Type": "application/json",
                    "Content-Length": str(len(body)),
                    "Connection": "close",
                    **step.headers,
                }
            )
            return Response(status.value, status.phrase, headers, body)
        return None

    async def _handle(self, connection: ServerConnection) -> None:
        opened, play = self._by_connection[id(connection)]
        assert not isinstance(play, Refuse)
        with contextlib.suppress(ConnectionClosed):  # the client closed first
            await play(connection, opened)
        await connection.wait_closed()
        opened.close_code = connection.protocol.close_code  # websockets 14 has no close_code
        if opened.closed_at is None:
            opened.closed_at = time.monotonic()
        opened.finished.set()


async def send(connection: ServerConnection, message: dict[str, Any]) -> None:
    await connection.send(json.dumps(message))


async def receive(connection: ServerConnection, opened: Opened) -> dict[str, Any]:
    """The client's next message, recorded on `opened`."""
    message = json.loads(await connection.recv())
    opened.received.append(message)
    return message


async def close(connection: ServerConnection, opened: Opened, code: int, reason: str = "") -> None:
    opened.closed_at = time.monotonic()
    await connection.close(code, reason)


def connected(subscribed: list[str], pending: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "connected",
        "account": "acc_01m6tx3k9f2qw8r7bznd5yvh4c",
        "connected": True,
        "max_symbols": 50,
        "subscribed": subscribed,
        "pending": pending or [],
        "unknown": [],
    }


def subscribed(symbols: list[str]) -> dict[str, Any]:
    return {"type": "subscribed", "symbols": symbols, "pending": [], "unknown": []}


def tick(symbol: str, bid: float = 1.08512) -> dict[str, Any]:
    return {
        "type": "tick",
        "symbol": symbol,
        "bid": bid,
        "ask": round(bid + 0.00012, 5),
        "last": 0.0,
        "volume": 0.0,
        "flags": 6,
        "time_msc": 1794067825114,
    }
