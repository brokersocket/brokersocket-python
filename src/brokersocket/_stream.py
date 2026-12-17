"""What the sync and async price streams share: checking symbols, the stream's URL, the set a
reconnect asks for, and what each refusal and close code means. No I/O.

A stream keeps the set of symbols its user asked for (with `symbols=`, `subscribe`,
`unsubscribe` and `set`), so a reconnect, which opens a new stream that knows nothing of the
last one, asks for the same set.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any, Literal, cast
from urllib.parse import quote

from websockets.exceptions import InvalidStatus

from ._core import account_path, parse_json, parse_retry_after
from .errors import (
    APIError,
    AuthenticationError,
    InvalidRequest,
    NotFound,
    RateLimited,
    Unavailable,
)

MAX_SYMBOLS = 50
MAX_SYMBOL_BYTES = 64
MAX_QUERY_BYTES = 2048

# Waits before reconnecting: 0.5 s doubling to 30 s, each times a random factor from 0.5 to 1.
FIRST_WAIT = 0.5
LONGEST_WAIT = 30.0
# A stream that stayed open this long was a good one: the next drop starts the waits again.
STABLE_SECONDS = 30.0

Change = Literal["subscribe", "unsubscribe", "set"]

# What to do after the stream closed: stop iterating, reconnect at once, or wait first.
Reconnect = Literal["end", "at_once", "back_off"]


def stream_url(base_url: str, account: str) -> str:
    """The stream's URL without its query: the base URL's http(s) swapped for ws(s)."""
    return "ws" + base_url.removeprefix("http") + account_path(account, "/prices/stream")


def check_symbols(symbols: Iterable[str]) -> tuple[str, ...]:
    """The names, each checked as the API checks it, without repeats, in the order given. At
    most 50, for an `unsubscribe` too."""
    if isinstance(symbols, (str, bytes)):
        raise invalid("symbols is a list of names, not one string.")
    names: dict[str, None] = {}
    for name in symbols:
        if not isinstance(name, str):  # pyright: ignore[reportUnnecessaryIsInstance]
            raise invalid(f"A symbol name is a string, not {type(name).__name__}.")
        try:
            size = len(name.encode())
        except UnicodeEncodeError:  # a lone surrogate
            raise invalid("A symbol name is valid UTF-8.") from None
        if not 1 <= size <= MAX_SYMBOL_BYTES:
            raise invalid(f"A symbol name is 1 to {MAX_SYMBOL_BYTES} bytes of UTF-8.")
        if "," in name or any(ord(c) < 0x20 or ord(c) == 0x7F for c in name):
            raise invalid("A symbol name has no commas and no ASCII control characters.")
        if name.strip() != name:
            raise invalid("A symbol name has no spaces at either end.")
        names[name] = None
    if len(names) > MAX_SYMBOLS:  # so every change message fits the stream's 8 KiB
        raise invalid(f"A change names at most {MAX_SYMBOLS} symbols.")
    return tuple(names)


def changed(current: tuple[str, ...], change: Change, names: tuple[str, ...]) -> tuple[str, ...]:
    """The set after a change, refused when it would watch more than a stream may."""
    if change == "subscribe":
        after = tuple(dict.fromkeys(current + names))
    elif change == "unsubscribe":
        after = tuple(name for name in current if name not in names)
    else:
        after = names
    if len(after) > MAX_SYMBOLS:
        raise invalid(f"A stream watches at most {MAX_SYMBOLS} symbols.")
    return after


def symbols_query(symbols: tuple[str, ...]) -> str | None:
    """The `symbols=` query for opening the stream, or None to open it with none: when the set
    is empty (an empty `symbols=` is refused) or too long for the query. A set left out of the
    query is sent with a `set` message once the stream's `connected` message comes."""
    if not symbols:
        return None
    text = "symbols=" + ",".join(quote(name, safe="") for name in symbols)
    return None if len(text) > MAX_QUERY_BYTES else text


def control(change: Change, names: tuple[str, ...]) -> str:
    """A change message. Names are sent as UTF-8, not escaped, so 50 of them fit in 8 KiB."""
    message = {"type": change, "symbols": list(names)}
    return json.dumps(message, ensure_ascii=False, separators=(",", ":"))


def invalid(message: str) -> InvalidRequest:
    """Refused before connecting, with the status and code the API would answer."""
    return InvalidRequest(message, status=400, code="invalid_request", body=None, raw=b"")


def refusal(refused: InvalidStatus) -> APIError:
    """The stream refused before it opened, as an ordinary HTTP answer."""
    response = refused.response
    status, headers, raw = response.status_code, response.headers, bytes(response.body or b"")
    parsed, body = parse_json(raw)
    fields = cast(dict[str, Any], body) if parsed and isinstance(body, dict) else {}
    code = fields.get("error")
    code = code if isinstance(code, str) else None
    message = fields.get("message")
    text = message if isinstance(message, str) else f"The price stream was refused ({status})."
    if status == 429:
        return RateLimited(
            text, status=status, code=code, body=body, raw=raw,
            retry_after=parse_retry_after(headers),
        )  # fmt: skip
    kind = _REFUSALS.get(status, APIError)
    return kind(text, status=status, code=code, body=body, raw=raw)


# The stream's refusals by status, whatever their code: 400 invalid_request or too_many_symbols,
# 401 missing_api_key or invalid_api_key, 404 no_such_account, and 503 or 504 while the account's
# host or Brokersocket restarts. 429 (rate_limited or too_many_streams) raises RateLimited.
_REFUSALS: dict[int, type[APIError]] = {
    400: InvalidRequest,
    401: AuthenticationError,
    404: NotFound,
    503: Unavailable,
    504: Unavailable,
}


def is_transient(error: APIError) -> bool:
    """A refusal worth reconnecting after: the account's host or Brokersocket is restarting."""
    return error.status in (503, 504)


# Close codes that end the stream for good, and the error each raises.
_FINAL_CLOSES: dict[int, tuple[type[APIError], str]] = {
    4001: (AuthenticationError, "The API key was rolled or revoked."),
    4004: (NotFound, "The account was deleted or removed from the workspace."),
    1009: (InvalidRequest, "A message sent on the stream was over 8 KiB."),
}


def after_close(code: int, reason: str) -> Reconnect | APIError:
    """What a close code means: stop, reconnect at once or after a wait, or an error to raise.
    The error's `status` is the close code, and `message` the close reason when there is one."""
    if code == 1000:
        return "end"
    if code == 4010:  # the account moved host
        return "at_once"
    if code in _FINAL_CLOSES:
        kind, default = _FINAL_CLOSES[code]
        return kind(reason or default, status=code, code=None, body=None, raw=b"")
    return "back_off"


def closed_message(code: int, reason: str) -> str:
    """Why a stream that reconnects no more ended, for APIConnectionError."""
    return f"The price stream closed with code {code}" + (f": {reason}." if reason else ".")


class Backoff:
    """The waits between reconnects."""

    def __init__(self, rand: Callable[[], float]) -> None:
        self.random = rand
        self.wait = FIRST_WAIT

    def reset(self) -> None:
        self.wait = FIRST_WAIT

    def next(self) -> float:
        wait = self.wait
        self.wait = min(LONGEST_WAIT, wait * 2)
        return wait * (0.5 + 0.5 * self.random())


if TYPE_CHECKING:
    _Adapter = logging.LoggerAdapter[logging.Logger]
else:
    _Adapter = logging.LoggerAdapter


class QuietLogger(_Adapter):
    """websockets' own logger with its DEBUG lines off: they list the opening request's
    headers, the API key's among them."""

    def isEnabledFor(self, level: int) -> bool:
        return level > logging.DEBUG and self.logger.isEnabledFor(level)


LOGGER = QuietLogger(logging.getLogger("websockets.client"), None)
