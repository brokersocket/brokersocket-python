"""The asynchronous client: the same calls as Brokersocket, awaited."""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterable
from types import TracebackType
from typing import Any, Literal, cast

import httpx
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidStatus

from ._control import (
    CONTROL_TIMEOUT,
    COPIERS,
    EA_COMPILE_URL,
    HOSTED_EAS,
    JOURNAL,
    RULES,
    WEBHOOKS,
    DeliveryStatus,
    EaLogKind,
    JournalOutcome,
    JournalReview,
    JournalSide,
    RuleOutcome,
    RuleQueryStatus,
    RuleScope,
    SizingMode,
    TraceCode,
    TraceResult,
    copier_path,
    data_file_query,
    delivery_path,
    ea_chart_path,
    ea_file_path,
    ea_logs_path,
    ea_logs_query,
    follower_path,
    hosted_ea_path,
    id_segment,
    journal_day_path,
    journal_trade_path,
    query,
    rule_path,
    webhook_path,
)
from ._core import (
    SEND,
    Attempt,
    Failed,
    Look,
    Spec,
    Wait,
    account_path,
    attach_key,
    bars_query,
    control_change,
    control_read,
    describe,
    drive,
    drive_wait,
    history_range,
    json_body,
    lookup,
    safe,
    symbol_path,
    ticket_segment,
    trade,
)
from ._hosted_eas import Upload, check_grant_source, compile_form, compile_spec, download_spec
from ._http import (
    DEFAULT_MAX_RETRIES,
    DEFAULT_RETRY_DEADLINE,
    DEFAULT_TIMEOUT,
    USER_AGENT,
    Options,
    answer,
    body_lost,
    build_request,
    check_wait,
    no_answer,
    options,
    request_auth,
    watch_response,
)
from ._stream import (
    LOGGER,
    STABLE_SECONDS,
    Backoff,
    Change,
    after_close,
    changed,
    check_symbols,
    closed_message,
    control,
    is_transient,
    refusal,
    stream_url,
    symbols_query,
)
from .errors import APIConnectionError, APIError, APITimeoutError, BrokersocketError
from .models import TradeRequest
from .prices import PriceEvent
from .types import (
    AccountView,
    ApplyRulePreset,
    AttachHostedEa,
    BarView,
    ChangeFollower,
    ChangeWebhook,
    CheckView,
    CloneRules,
    CloseAllOutcome,
    Copier,
    CopierDeleted,
    CopierFollowerRemoved,
    CopierFollowerSymbols,
    CopierList,
    CopierLotPreview,
    CopierScorecard,
    CopierStatus,
    CopyTraceDetail,
    CopyTracePage,
    CreateCopier,
    CreateCopierFollower,
    CreateEaCompileUrl,
    CreateEaUploads,
    CreateRule,
    DealView,
    EaAccountList,
    EaAction,
    EaAutoTrading,
    EaChange,
    EaChartEdit,
    EaChartInput,
    EaCompileResult,
    EaCompileUrl,
    EaDataFileCommit,
    EaDataFiles,
    EaDetail,
    EaFileScan,
    EaFileToUpload,
    EaLogTail,
    EaReplace,
    EaRollback,
    EaSourceFile,
    EaUploaded,
    EaUploadGrants,
    EaUrls,
    FillingParam,
    HistoryOrderView,
    JournalDayShown,
    JournalPlaybookList,
    JournalStats,
    JournalTagList,
    JournalTradePage,
    JournalTradeShown,
    KillSwitchOutcome,
    KillSwitchView,
    LiftRule,
    NewWebhook,
    OrderTypeParam,
    PendingOrderView,
    PositionSide,
    PositionView,
    PreviewRule,
    PutFollowerSymbols,
    RuleDeleted,
    RuleExecutionPage,
    RuleExecutionShown,
    RuleLifted,
    RuleList,
    RulePackList,
    RulePreview,
    RuleSaved,
    RuleSavedAll,
    RuleShown,
    RuleStatusList,
    SymbolSummaryView,
    SymbolView,
    TickView,
    Timeframe,
    TypeTimeParam,
    UpdateCopier,
    UpdateJournalDay,
    UpdateJournalTrade,
    UpdateRule,
    Webhook,
    WebhookDeleted,
    WebhookDeliveryDetail,
    WebhookDeliveryPage,
    WebhookList,
    WebhookTestOutcome,
    WebhookTestRequest,
)

__all__ = [
    "AsyncAccount",
    "AsyncBrokersocket",
    "AsyncPriceStream",
    "Copiers",
    "HostedEas",
    "Journal",
    "Rules",
    "Webhooks",
]


class AsyncBrokersocket:
    """An asyncio client for the Brokersocket API. Its calls are those of Brokersocket, awaited.

    `api_key` defaults to the BROKERSOCKET_API_KEY environment variable. `timeout` is per
    attempt, in seconds. A call that fails in a way worth repeating is tried again up to
    `max_retries` times, with the same idempotency key, and no new attempt starts
    `retry_deadline` seconds after the first one began. Copier, webhook, rules, journal and
    hosted EA changes carry no key, so they are sent once and never repeated. Pass your own
    `http_client` for proxies or custom transports.
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str | None = None,
        timeout: float | None = None,
        max_retries: int = DEFAULT_MAX_RETRIES,
        retry_deadline: float = DEFAULT_RETRY_DEADLINE,
        http_client: httpx.AsyncClient | None = None,
        _clock: Callable[[], float] | None = None,
        _sleep: Callable[[float], Awaitable[None]] | None = None,
        _random: Callable[[], float] | None = None,
    ) -> None:
        opts = options(api_key, base_url, timeout, max_retries, retry_deadline, _clock, _random)
        self._owns_http = http_client is None
        self._requester = _Requester(
            opts, http_client or httpx.AsyncClient(), _sleep or asyncio.sleep
        )
        self.copiers = Copiers(self._requester)
        self.webhooks = Webhooks(self._requester)
        self.rules = Rules(self._requester)
        self.journal = Journal(self._requester)
        self.hosted_eas = HostedEas(self._requester)

    def account(self, account_id: str) -> AsyncAccount:
        """The handle for one account: every call is for one account."""
        account_path(account_id, "/")
        return AsyncAccount(self._requester, account_id)

    async def close(self) -> None:
        """Close the HTTP connections, unless the client was given its own http_client."""
        if self._owns_http:
            await self._requester.http.aclose()

    async def __aenter__(self) -> AsyncBrokersocket:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.close()

    def __repr__(self) -> str:
        return f"AsyncBrokersocket(base_url={self._requester.options.base_url!r})"


class _Requester:
    """Runs a call's spec through the core, doing the HTTP and the sleeping."""

    def __init__(
        self, opts: Options, http: httpx.AsyncClient, sleep: Callable[[float], Awaitable[None]]
    ) -> None:
        self.options = opts
        self.http = http
        self.sleep = sleep

    async def call(
        self,
        spec: Spec,
        timeout: float | None,
        max_retries: int | None,
        default_timeout: float = DEFAULT_TIMEOUT,
    ) -> Any:
        settings = self.options.settings(max_retries)
        attempt_timeout = self.options.attempt_timeout(timeout, default_timeout)
        run = drive(spec, settings)
        step = next(run)
        try:
            while True:
                if step is SEND:
                    step = run.send(await self.attempt(spec, attempt_timeout))
                else:
                    assert isinstance(step, Wait)
                    try:
                        await self.sleep(step.seconds)
                    except Exception as error:
                        step = run.throw(error)  # the core decides how the call ends
                    else:
                        step = run.send(None)
        except StopIteration as done:
            return done.value
        finally:
            run.close()

    async def trade(self, spec: Spec, timeout: float | None, max_retries: int | None) -> Any:
        """A trade call. A cancellation or interrupt passes through as it is, with the key
        set on it where it can carry one; nothing is sent after it."""
        try:
            return await self.call(spec, timeout, max_retries)
        except BrokersocketError:
            raise
        except BaseException as error:
            attach_key(error, spec.idempotency_key)
            raise

    async def wait(self, spec: Spec, timeout: float) -> TradeRequest:
        run = drive_wait(check_wait(timeout), self.options.clock)
        step = next(run)
        try:
            while True:
                if isinstance(step, Look):
                    step = run.send(await self.look(spec, step.seconds))
                else:
                    await self.sleep(step.seconds)
                    step = run.send(None)
        except StopIteration as done:
            return cast(TradeRequest, done.value)
        finally:
            run.close()

    async def look(self, spec: Spec, seconds: float) -> TradeRequest | BrokersocketError:
        """One lookup for wait(), over within `seconds` all told (the HTTP timeout applies to
        each network operation, so a slow answer could otherwise run past wait()'s deadline).
        A lookup that runs over is canceled and left to wind down on its own (its cleanup may
        be slow): it is only a read."""
        attempt_timeout = min(self.options.attempt_timeout(None), seconds)
        try:
            if math.isinf(seconds):
                return cast(TradeRequest, await self.call(spec, attempt_timeout, 0))
            return await _Deadline().race(self.call(spec, attempt_timeout, 0), seconds)
        except BrokersocketError as error:
            return error

    async def attempt(self, spec: Spec, timeout: float) -> Attempt:
        """One attempt, and what it came to. A failure is placed by when it happened: before
        sending (nothing sent), or once sending began (it may have reached the host)."""
        if self.http.is_closed:
            return Failed(RuntimeError("The HTTP client has been closed."), maybe_sent=False)
        try:
            request, body = build_request(self.http, spec, self.options, timeout)
        except Exception as error:
            return Failed(error, maybe_sent=False)
        try:
            # Redirects would be sends the retry policy can't see: the API doesn't redirect.
            response = await self.http.send(
                request, stream=True, follow_redirects=False, auth=request_auth(spec)
            )
        except httpx.TransportError as error:
            return no_answer(error, body)
        except Exception as error:
            # Not the transport's: a request or response hook, say. Response hooks run after
            # the answer arrived, so it may have been sent.
            return Failed(error, maybe_sent=True)
        received = watch_response(response)
        content = bytearray()
        try:
            async for chunk in response.aiter_bytes():
                content += chunk
        except Exception as error:
            if not received.finished:
                if isinstance(error, httpx.HTTPError):
                    return body_lost(response, error, bytes(content))
                return Failed(error, maybe_sent=True)
            # The body was read to the end and closing it failed: the answer is all here.
            # (Were a compressed tail lost with it, the JSON won't parse: maybe sent too.)
        finally:
            # A failure to clean up doesn't change what the attempt came to.
            with contextlib.suppress(Exception):
                await response.aclose()
        return answer(response, bytes(content))


class _Deadline:
    """Runs one lookup in the background and stops waiting for it at the deadline.

    The lookup is only a read, so if it is still running then it winds down on its own. Its
    cleanup may be slow, so it is canceled without being awaited."""

    async def race(self, lookup: Awaitable[Any], seconds: float) -> TradeRequest:
        looking = asyncio.ensure_future(lookup)
        try:
            await asyncio.wait({looking}, timeout=seconds)
        except BaseException:
            abandon(looking)
            raise
        if not looking.done():
            abandon(looking)
            raise APITimeoutError("The lookup did not answer within wait()'s timeout.")
        return cast(TradeRequest, looking.result())


class AsyncAccount:
    """One account's calls. Get it with `AsyncBrokersocket.account(id)`."""

    def __init__(self, requester: _Requester, account_id: str) -> None:
        self._requester = requester
        self.id = account_id
        self.positions = Positions(requester, account_id)
        self.orders = Orders(requester, account_id)
        self.requests = Requests(requester, account_id)
        self.history = History(requester, account_id)
        self.symbols = Symbols(requester, account_id)
        self.kill_switch = KillSwitch(requester, account_id)
        self.prices = Prices(requester, account_id)

    async def get(
        self, *, timeout: float | None = None, max_retries: int | None = None
    ) -> AccountView:
        """The account: its terminal's status, and figures from the terminal's last report.

        `platform` is "mt5", "mt4" or "ctrader": the calls are the same for all three, and the
        ones the account's platform can't do raise InvalidRequest (not_supported_on_mt4 or
        not_supported_on_ctrader).
        """
        spec = safe("account", "GET", self.id, "/")
        return cast(AccountView, await self._requester.call(spec, timeout, max_retries))

    def __repr__(self) -> str:
        return f"AsyncAccount({self.id!r})"


class _Resource:
    def __init__(self, requester: _Requester, account_id: str) -> None:
        self._requester = requester
        self._account = account_id


class Positions(_Resource):
    async def list(
        self, *, timeout: float | None = None, max_retries: int | None = None
    ) -> list[PositionView]:
        """The open positions."""
        spec = safe("positions", "GET", self._account, "/positions")
        return cast(list[PositionView], await self._requester.call(spec, timeout, max_retries))

    async def close_all(
        self,
        *,
        symbol: str | None = None,
        side: PositionSide | None = None,
        magic: int | None = None,
        deviation: int | None = None,
        comment: str | None = None,
        type_filling: FillingParam | None = None,
        cancel_pending: bool | None = None,
        idempotency_key: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> CloseAllOutcome:
        """Close every open position that matches the filters (all of them with none).

        Each close is recorded under the idempotency key and the position's ticket, so sending
        the same key again never sends a second close for a position. Each entry in `closed`
        carries its request with what the close realized so far (`realised`). On MT5, without
        `type_filling` each close takes its symbol's mode as `close` does, but is never refused
        for it: where the symbol leaves no mode to pick, the close goes with "return".

        Pending orders are left alone unless `cancel_pending` is True: then every pending order
        is canceled first, every position open after that is closed, and the account is read
        again. It flattens the whole account, so it takes no `symbol`, `side` or `magic`
        (InvalidRequest, nothing sent). The outcome adds `cancellations` (removals sent),
        `cancel_failed` (orders nothing reached the broker for) and `orders_remaining`, and
        `flat` is True only when that read finds no position and no pending order, and there is
        no outstanding trade that could add exposure (one without a known outcome).

        The same key, with the same arguments, sends only what never reached the broker (the
        entries in `failed` and `cancel_failed`) and never touches what opened since; other
        arguments raise InvalidRequest (idempotency_key_reused). A rejected close or
        cancellation is not sent again with the same key. A new key reads the account again and
        closes the positions that match then, such as one a trade without a known outcome opened.
        """
        fields = {
            "symbol": symbol,
            "side": side,
            "magic": magic,
            "deviation": deviation,
            "comment": comment,
            "type_filling": type_filling,
            "cancel_pending": cancel_pending,
        }
        body = None if all(value is None for value in fields.values()) else fields
        spec = trade(
            "close_all_positions", "POST", self._account, "/positions/close-all", body,
            idempotency_key, returns_json=True,
        )  # fmt: skip
        return cast(CloseAllOutcome, await self._requester.trade(spec, timeout, max_retries))

    async def set_levels(
        self,
        ticket: int,
        *,
        sl: float,
        tp: float,
        idempotency_key: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> TradeRequest:
        """Set a position's stop loss and take profit (0 removes one). Give both."""
        path = f"/positions/{ticket_segment(ticket)}"
        body = {"sl": sl, "tp": tp}
        spec = trade("set_position_levels", "PATCH", self._account, path, body, idempotency_key)
        return cast(TradeRequest, await self._requester.trade(spec, timeout, max_retries))

    async def close(
        self,
        ticket: int,
        *,
        volume: float,
        type_filling: FillingParam | None = None,
        price: float | None = None,
        deviation: int | None = None,
        magic: int | None = None,
        comment: str | None = None,
        idempotency_key: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> TradeRequest:
        """Close all of a position, or part of it with a smaller volume.

        `type_filling` is optional. Left out on MT5, the position's symbol decides, as for a
        market order in `orders.place`, and the answer's `sent["type_filling"]` is the mode
        sent; when the symbol leaves no mode to pick it raises InvalidRequest
        (filling_unavailable), and a symbol the broker lacks NotFound (no_such_symbol): nothing
        is sent. With it left out, a TerminalError or TerminalTimeout also means nothing was
        sent. A mode you give is sent as it is, with no symbol read: a TerminalError then ends in
        OutcomeUnknown, while a TerminalTimeout (from reading the position, made whatever the
        mode) still means nothing was sent. It is ignored on MT4 accounts, and cTrader takes
        "ioc" only, the default. On MT4 the remaining volume of a partial close gets a new
        ticket, in `result["remainder_ticket"]`: use it for the position from then on.

        The answer's `realised` totals the closing deals' profit, commission, swap and fee once
        its `status` is "known"; while it is "pending" or "unknown", look the request up later.
        """
        path = f"/positions/{ticket_segment(ticket)}/close"
        body = {
            "volume": volume,
            "type_filling": type_filling,
            "price": price,
            "deviation": deviation,
            "magic": magic,
            "comment": comment,
        }
        spec = trade(
            "close_position", "POST", self._account, path, body, idempotency_key,
            reads_symbol_first=type_filling is None,
        )  # fmt: skip
        return cast(TradeRequest, await self._requester.trade(spec, timeout, max_retries))

    async def close_by(
        self,
        ticket: int,
        *,
        position_by: int,
        idempotency_key: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> TradeRequest:
        """Close a position against an opposite one on the same symbol. Not on cTrader: it
        raises InvalidRequest (not_supported_on_ctrader).

        The answer's `realised` totals the closing deals of both positions once its `status` is
        "known"; while it is "pending" or "unknown", look the request up later.
        """
        path = f"/positions/{ticket_segment(ticket)}/close-by"
        body = {"position_by": position_by}
        spec = trade("close_by", "POST", self._account, path, body, idempotency_key)
        return cast(TradeRequest, await self._requester.trade(spec, timeout, max_retries))


class Orders(_Resource):
    async def list(
        self, *, timeout: float | None = None, max_retries: int | None = None
    ) -> list[PendingOrderView]:
        """The pending orders."""
        spec = safe("pending_orders", "GET", self._account, "/orders")
        return cast(list[PendingOrderView], await self._requester.call(spec, timeout, max_retries))

    async def place(
        self,
        *,
        symbol: str,
        type: OrderTypeParam,
        volume: float,
        type_filling: FillingParam | None = None,
        price: float | None = None,
        stoplimit: float | None = None,
        sl: float | None = None,
        tp: float | None = None,
        deviation: int | None = None,
        type_time: TypeTimeParam | None = None,
        expiration: int | None = None,
        magic: int | None = None,
        comment: str | None = None,
        idempotency_key: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> TradeRequest:
        """Place a market or pending order: one trade request, sent once.

        `type_filling` is optional. Left out on MT5, the symbol decides: a pending order sends
        "return", and a market order "fok" if the symbol allows it, else "ioc" if it allows
        that, else what its execution mode takes ("fok" under instant or request execution,
        "return" under exchange execution). The answer's `sent["type_filling"]` is the mode
        sent. A mode you give is sent as it is. When the symbol leaves no mode to pick (its
        details can't be read, or market execution allows neither "fok" nor "ioc"), it raises
        InvalidRequest (filling_unavailable) and nothing is sent. With it left out, a
        TerminalError or TerminalTimeout (the terminal failed that read) also means nothing was
        sent; with a mode given, nothing is read and those end in OutcomeUnknown. It is ignored
        on MT4 accounts, and on cTrader a market order takes "ioc" only, the default.
        Stop-limit orders and `type_time` "day" or "specified_day" are MT5 only: other accounts
        raise InvalidRequest (not_supported_on_mt4 or not_supported_on_ctrader).
        On cTrader a market order's `sl` and `tp` are set after the fill: read the position for
        them.

        The answer is the recorded request in whatever state it reached (read `state`). Every
        retry inside this call sends the same idempotency key; calling again is a new trade.
        """
        body = order_fields(locals())
        spec = trade(
            "place_order", "POST", self._account, "/orders", body, idempotency_key,
            reads_symbol_first=type_filling is None,
        )  # fmt: skip
        return cast(TradeRequest, await self._requester.trade(spec, timeout, max_retries))

    async def check(
        self,
        *,
        symbol: str,
        type: OrderTypeParam,
        volume: float,
        type_filling: FillingParam | None = None,
        price: float | None = None,
        stoplimit: float | None = None,
        sl: float | None = None,
        tp: float | None = None,
        deviation: int | None = None,
        type_time: TypeTimeParam | None = None,
        expiration: int | None = None,
        magic: int | None = None,
        comment: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> CheckView:
        """MT5's dry run of an order (OrderCheck): sends nothing to the broker.

        MT5 accounts only: others raise InvalidRequest (not_supported_on_mt4 or
        not_supported_on_ctrader). Left out, `type_filling` is the mode `place` would send (in
        `sent["type_filling"]`), or InvalidRequest (filling_unavailable) where `place` would
        refuse.
        """
        body = json_body(order_fields(locals()))
        spec = safe("check_order", "POST", self._account, "/orders/check", body=body)
        return cast(CheckView, await self._requester.call(spec, timeout, max_retries))

    async def modify(
        self,
        ticket: int,
        *,
        price: float,
        sl: float,
        tp: float,
        type_time: TypeTimeParam,
        stoplimit: float | None = None,
        expiration: int | None = None,
        idempotency_key: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> TradeRequest:
        """Change a pending order's levels. Every level is replaced: give the ones you keep.

        `stoplimit` and `type_time` "day" or "specified_day" are MT5 only: other accounts raise
        InvalidRequest (not_supported_on_mt4 or not_supported_on_ctrader). cTrader can't make a
        specified-time order "gtc": cancel it and place it again.
        """
        path = f"/orders/{ticket_segment(ticket)}"
        body = {
            "price": price,
            "sl": sl,
            "tp": tp,
            "type_time": type_time,
            "stoplimit": stoplimit,
            "expiration": expiration,
        }
        spec = trade("modify_order", "PATCH", self._account, path, body, idempotency_key)
        return cast(TradeRequest, await self._requester.trade(spec, timeout, max_retries))

    async def cancel(
        self,
        ticket: int,
        *,
        idempotency_key: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> TradeRequest:
        """Cancel a pending order."""
        path = f"/orders/{ticket_segment(ticket)}"
        spec = trade("cancel_order", "DELETE", self._account, path, None, idempotency_key)
        return cast(TradeRequest, await self._requester.trade(spec, timeout, max_retries))


class Requests(_Resource):
    async def get(
        self, request_id: str, *, timeout: float | None = None, max_retries: int | None = None
    ) -> TradeRequest:
        """A recorded trade request by its id (`req_...`), whatever its state."""
        spec = lookup(self._account, request_id)
        return cast(TradeRequest, await self._requester.call(spec, timeout, max_retries))

    async def wait(self, request_id: str, *, timeout: float = 30.0) -> TradeRequest:
        """Look a request up until it is final or `timeout` seconds pass, then return it.

        It returns the request as it stands at the timeout (pending or unknown included): it
        never raises for "still pending", and it only ever looks up, never sends. A 401 or 404
        is raised; other failures are polled through until the timeout.
        """
        spec = lookup(self._account, request_id)
        return await self._requester.wait(spec, timeout)


class History(_Resource):
    async def deals(
        self,
        from_: int,
        to: int,
        *,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> list[DealView]:
        """Deals from `from_` to `to`, both included: broker server time in seconds, not UTC."""
        spec = safe(
            "history_deals",
            "GET",
            self._account,
            "/history/deals",
            query=history_range(from_, to),
        )
        return cast(list[DealView], await self._requester.call(spec, timeout, max_retries))

    async def orders(
        self,
        from_: int,
        to: int,
        *,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> list[HistoryOrderView]:
        """Orders no longer pending, from `from_` to `to` (broker server time in seconds)."""
        spec = safe(
            "history_orders",
            "GET",
            self._account,
            "/history/orders",
            query=history_range(from_, to),
        )
        return cast(list[HistoryOrderView], await self._requester.call(spec, timeout, max_retries))


class Symbols(_Resource):
    async def list(
        self, *, timeout: float | None = None, max_retries: int | None = None
    ) -> list[SymbolSummaryView]:
        """Every symbol the broker has."""
        spec = safe("symbols", "GET", self._account, "/symbols")
        return cast(list[SymbolSummaryView], await self._requester.call(spec, timeout, max_retries))

    async def get(
        self, name: str, *, timeout: float | None = None, max_retries: int | None = None
    ) -> SymbolView:
        """A symbol's specification, by its name exactly as the broker spells it."""
        spec = safe("symbol", "GET", self._account, symbol_path(name))
        return cast(SymbolView, await self._requester.call(spec, timeout, max_retries))

    async def tick(
        self, name: str, *, timeout: float | None = None, max_retries: int | None = None
    ) -> TickView:
        """A symbol's latest price."""
        spec = safe("tick", "GET", self._account, symbol_path(name) + "/tick")
        return cast(TickView, await self._requester.call(spec, timeout, max_retries))

    async def bars(
        self,
        name: str,
        *,
        timeframe: Timeframe,
        count: int | None = None,
        from_: int | None = None,
        to: int | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> list[BarView]:
        """The symbol's price bars, oldest first, from the terminal's history."""
        spec = safe(
            "bars",
            "GET",
            self._account,
            symbol_path(name) + "/bars",
            query=bars_query(timeframe, count, from_, to),
        )
        return cast(list[BarView], await self._requester.call(spec, timeout, max_retries))


class KillSwitch(_Resource):
    async def get(
        self, *, timeout: float | None = None, max_retries: int | None = None
    ) -> KillSwitchView:
        """Whether the account's kill switch is engaged."""
        spec = safe("kill_switch", "GET", self._account, "/kill-switch")
        return cast(KillSwitchView, await self._requester.call(spec, timeout, max_retries))

    async def engage(
        self,
        *,
        deviation: int | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> KillSwitchOutcome:
        """Engage the kill switch: block new exposure until it is lifted, close every position
        and cancel every pending order. On an account with Hosted EAs, new orders are blocked
        first, then the EAs are stopped, then orders are canceled and positions closed. Safe to
        repeat: engaging again retries what is left. If the terminal doesn't answer,
        AccountUnavailable carries `kill_switch`: the switch is engaged all the same. When the
        account's Hosted EAs can't be stopped, it raises Unavailable with code
        `hosted_ea_not_stopped` after the retries: the switch is engaged and blocks new orders,
        but the EAs may still be trading and nothing was canceled or closed. The switch view is in
        `error.body["kill_switch"]`; engage it again shortly to stop them and close what is open.
        Each entry in `closed` carries its request with what the close realized so far
        (`realised`). On MT5 each close takes its symbol's filling mode as `positions.close`
        does without `type_filling`, and goes with "return" where the symbol leaves no mode to
        pick.
        """
        body = None if deviation is None else json_body({"deviation": deviation})
        spec = safe("engage_kill_switch", "POST", self._account, "/kill-switch", body=body)
        return cast(KillSwitchOutcome, await self._requester.call(spec, timeout, max_retries))

    async def lift(
        self, *, timeout: float | None = None, max_retries: int | None = None
    ) -> KillSwitchView:
        """Lift the manual kill switch lock, so new exposure is allowed again. A rule's own lock
        stays until it is lifted with `rules.lift_lock`; while one holds the switch the answer
        still has `engaged: true` and `message` names the rule."""
        spec = safe("lift_kill_switch", "DELETE", self._account, "/kill-switch")
        return cast(KillSwitchView, await self._requester.call(spec, timeout, max_retries))


class Prices(_Resource):
    def stream(self, symbols: Iterable[str] = (), *, reconnect: bool = True) -> AsyncPriceStream:
        """The account's live prices over a WebSocket, as `Brokersocket`'s `prices.stream()`:
        use it with `async with` and `async for`. Not awaited: the stream opens on the first
        iteration. `subscribe`, `unsubscribe`, `set` and `close` are awaited."""
        return AsyncPriceStream(self._requester.options, self._account, symbols, reconnect)


class _Connect(connect):
    """Never follows a redirect: the API doesn't redirect, and following one would send the key
    on to a URL nobody chose."""

    def process_redirect(self, exc: Exception) -> Exception | str:
        return exc


class AsyncPriceStream:
    """An account's live prices: get it with `account(id).prices.stream()`.

    A change made before the stream's `connected` message is sent with the whole set once it
    comes. A refused change comes back as an `error` message and the stream stays open.
    """

    def __init__(
        self, opts: Options, account: str, symbols: Iterable[str], reconnect: bool
    ) -> None:
        self._options = opts
        self._url = stream_url(opts.base_url, account)
        self._symbols = changed((), "set", check_symbols(symbols))
        self._reconnect = reconnect
        self._socket: ClientConnection | None = None
        # Set once the open stream's `connected` message came: changes are sent from then on.
        self._live = False
        self._closed = False
        self._woken = asyncio.Event()
        self._events = self._run()

    @property
    def symbols(self) -> tuple[str, ...]:
        """The symbols asked for, which a reconnect asks for again."""
        return self._symbols

    async def subscribe(self, symbols: Iterable[str]) -> None:
        """Watch these symbols too. The stream answers with a `subscribed` message."""
        await self._change("subscribe", symbols)

    async def unsubscribe(self, symbols: Iterable[str]) -> None:
        """Stop watching these symbols. One not watched is fine."""
        await self._change("unsubscribe", symbols)

    async def set(self, symbols: Iterable[str]) -> None:
        """Watch exactly these symbols. An empty list watches none and leaves the stream open."""
        await self._change("set", symbols)

    async def close(self) -> None:
        """Close the stream (1000): iteration ends, without the messages not yet yielded."""
        self._closed = True
        self._woken.set()
        if self._socket is not None:
            await self._socket.close()

    def __aiter__(self) -> AsyncPriceStream:
        return self

    async def __anext__(self) -> PriceEvent:
        return await anext(self._events)

    async def __aenter__(self) -> AsyncPriceStream:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.close()
        await self._events.aclose()

    def __repr__(self) -> str:
        return f"AsyncPriceStream({self._url!r}, symbols={self._symbols!r})"

    async def _change(self, change: Change, symbols: Iterable[str]) -> None:
        names = check_symbols(symbols)
        self._symbols = changed(self._symbols, change, names)
        if self._live and self._socket is not None:
            # A stream closing now reconnects with the new set.
            with contextlib.suppress(ConnectionClosed):
                await self._socket.send(control(change, names))

    async def _run(self) -> AsyncGenerator[PriceEvent, None]:
        backoff = Backoff(self._options.random)
        while True:
            opening = await self._open(backoff)
            if opening is None:
                return
            socket, queried = opening
            opened = self._options.clock()
            try:
                while True:
                    event = cast(PriceEvent, json.loads(await socket.recv()))
                    if self._closed:  # nothing buffered is yielded after close()
                        return
                    if event["type"] == "connected" and not self._live:
                        await self._go_live(socket, queried)
                    yield event
            except ConnectionClosed as closed:
                code, reason = (closed.rcvd.code, closed.rcvd.reason) if closed.rcvd else (1006, "")
            finally:
                self._socket = None
                self._live = False
                await socket.close()
            if self._closed:
                return
            outcome = after_close(code, reason)
            if isinstance(outcome, APIError):
                raise outcome
            if outcome == "end":
                return
            if not self._reconnect:
                raise APIConnectionError(closed_message(code, reason))
            if self._options.clock() - opened >= STABLE_SECONDS:
                backoff.reset()
            if outcome == "back_off":
                await self._wait(backoff.next())

    async def _go_live(self, socket: ClientConnection, queried: tuple[str, ...]) -> None:
        """The stream's `connected` message came: changes are sent from now on, and first the
        set, when it changed while the stream opened or was too long for the query."""
        self._live = True
        if self._symbols != queried:
            with contextlib.suppress(ConnectionClosed):
                await socket.send(control("set", self._symbols))

    async def _open(self, backoff: Backoff) -> tuple[ClientConnection, tuple[str, ...]] | None:
        """Opens the stream, trying again while that is worth it: the stream and the set its
        query asked for. None once it is closed."""
        while not self._closed:
            asked = self._symbols
            text = symbols_query(asked)
            try:
                socket = await _Connect(
                    self._url if text is None else f"{self._url}?{text}",
                    additional_headers={"Authorization": f"Bearer {self._options.api_key}"},
                    user_agent_header=USER_AGENT,
                    logger=LOGGER,
                )
            except InvalidStatus as refused:
                error = refusal(refused)
                if not (self._reconnect and is_transient(error)):
                    raise error from refused
            except (OSError, InvalidHandshake) as failed:  # TimeoutError is an OSError
                if not self._reconnect:
                    message = f"The price stream did not open: {describe(failed)}"
                    raise APIConnectionError(message) from failed
            else:
                if self._closed:
                    await socket.close()
                    return None
                self._socket = socket  # for close(), which works before `connected`
                return socket, (asked if text else ())
            await self._wait(backoff.next())
        return None

    async def _wait(self, seconds: float) -> None:
        """Waits before reconnecting, cut short by close()."""
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self._woken.wait(), seconds)


class Copiers:
    """The Trade copier: `client.copiers`, its calls awaited. Every call is for the key's
    workspace.

    Reads are tried again like any read. A change (create, update, delete, the kill switch, a
    Follower or symbol change) is sent once and never repeated, since the copier service can't
    recognize a repeat: if it raises APIConnectionError, or Unavailable with code
    control_unavailable, the change may have been made, so read the copier before sending it
    again. Answers are the API's JSON as it came.
    """

    def __init__(self, requester: _Requester) -> None:
        self._requester = requester

    async def _call(self, spec: Spec, timeout: float | None, max_retries: int | None) -> Any:
        return await self._requester.call(spec, timeout, max_retries, CONTROL_TIMEOUT)

    async def list(
        self, *, timeout: float | None = None, max_retries: int | None = None
    ) -> CopierList:
        """Every copier, briefly, in `copiers`."""
        spec = control_read("list_copiers", COPIERS)
        return cast(CopierList, await self._call(spec, timeout, max_retries))

    async def get(
        self, copier_id: str, *, timeout: float | None = None, max_retries: int | None = None
    ) -> Copier:
        """One copier, with its Followers and whether every host has its current revision."""
        spec = control_read("copier", copier_path(copier_id))
        return cast(Copier, await self._call(spec, timeout, max_retries))

    async def create(self, body: CreateCopier, *, timeout: float | None = None) -> Copier:
        """Make a copier from a Master account to 1 to 20 Followers. It starts at once; each
        Follower's exact symbol matches are confirmed, and the rest wait for
        `put_follower_symbols`."""
        spec = control_change("create_copier", "POST", COPIERS, body)
        return cast(Copier, await self._call(spec, timeout, None))

    async def update(
        self, copier_id: str, body: UpdateCopier, *, timeout: float | None = None
    ) -> Copier:
        """Rename, pause or resume a copier. Paused, closes still reach the Followers."""
        spec = control_change("update_copier", "PATCH", copier_path(copier_id), body)
        return cast(Copier, await self._call(spec, timeout, None))

    async def delete(self, copier_id: str, *, timeout: float | None = None) -> CopierDeleted:
        """Delete a copier. Copied positions stay open and nothing closes them any more: to
        keep closes flowing, pause it instead."""
        spec = control_change("delete_copier", "DELETE", copier_path(copier_id))
        return cast(CopierDeleted, await self._call(spec, timeout, None))

    async def preview(
        self,
        *,
        master: str,
        follower: str,
        mode: SizingMode,
        value: float,
        max_lots: float | str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> CopierLotPreview:
        """What a 1.00 lot Master trade would be on a Follower with this sizing, capped at
        `max_lots` (a number such as 6 or "6", or "off" for no cap; left out, the default
        cap). Stores nothing."""
        params = query(master=master, follower=follower, mode=mode, value=value, max_lots=max_lots)
        spec = control_read("preview_copier", f"{COPIERS}/preview", params)
        return cast(CopierLotPreview, await self._call(spec, timeout, max_retries))

    async def engage_kill_switch(self, copier_id: str, *, timeout: float | None = None) -> Copier:
        """Engage the copier's kill switch: every copied position on every Follower is closed,
        and new copies are skipped until it is lifted. The Master isn't touched."""
        path = copier_path(copier_id, "/kill-switch")
        spec = control_change("engage_copier_kill_switch", "POST", path)
        return cast(Copier, await self._call(spec, timeout, None))

    async def lift_kill_switch(self, copier_id: str, *, timeout: float | None = None) -> Copier:
        """Lift the copier's kill switch: the Master's next trades copy again."""
        path = copier_path(copier_id, "/kill-switch")
        spec = control_change("lift_copier_kill_switch", "DELETE", path)
        return cast(Copier, await self._call(spec, timeout, None))

    async def add_follower(
        self, copier_id: str, body: CreateCopierFollower, *, timeout: float | None = None
    ) -> Copier:
        """Add a Follower, with optional settings (any left out get the default)."""
        path = copier_path(copier_id, "/followers")
        spec = control_change("add_follower", "POST", path, body)
        return cast(Copier, await self._call(spec, timeout, None))

    async def change_follower(
        self,
        copier_id: str,
        follower_id: str,
        body: ChangeFollower,
        *,
        timeout: float | None = None,
    ) -> Copier:
        """Change a Follower's settings, turn its copying off or on, or resume it (from a pause
        by conflict or spec drift)."""
        path = follower_path(copier_id, follower_id)
        spec = control_change("change_follower", "PATCH", path, body)
        return cast(Copier, await self._call(spec, timeout, None))

    async def remove_follower(
        self, copier_id: str, follower_id: str, *, timeout: float | None = None
    ) -> CopierFollowerRemoved:
        """Remove a Follower. Its copied positions stay open for you to manage."""
        path = follower_path(copier_id, follower_id)
        spec = control_change("remove_follower", "DELETE", path)
        return cast(CopierFollowerRemoved, await self._call(spec, timeout, None))

    async def follower_symbols(
        self,
        copier_id: str,
        follower_id: str,
        *,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> CopierFollowerSymbols:
        """A Follower's symbol mappings as a scan would leave them now. Stores nothing."""
        path = follower_path(copier_id, follower_id, "/symbols")
        spec = control_read("follower_symbols", path)
        return cast(
            CopierFollowerSymbols,
            await self._call(spec, timeout, max_retries),
        )

    async def put_follower_symbols(
        self,
        copier_id: str,
        follower_id: str,
        body: PutFollowerSymbols,
        *,
        timeout: float | None = None,
    ) -> CopierFollowerSymbols:
        """Save your choices for 1 to 500 Master symbols; the rest stay as they are."""
        path = follower_path(copier_id, follower_id, "/symbols")
        spec = control_change("put_follower_symbols", "PUT", path, body)
        return cast(CopierFollowerSymbols, await self._call(spec, timeout, None))

    async def rescan_follower_symbols(
        self, copier_id: str, follower_id: str, *, timeout: float | None = None
    ) -> CopierFollowerSymbols:
        """Scan both accounts' symbols again and store what changed."""
        path = follower_path(copier_id, follower_id, "/symbols/rescan")
        spec = control_change("rescan_follower_symbols", "POST", path)
        return cast(CopierFollowerSymbols, await self._call(spec, timeout, None))

    async def status(
        self, copier_id: str, *, timeout: float | None = None, max_retries: int | None = None
    ) -> CopierStatus:
        """What every host the copier involves holds now. A host that doesn't answer within 3
        seconds is listed in `unanswered_hosts`."""
        spec = control_read("copier_status", copier_path(copier_id, "/status"))
        return cast(CopierStatus, await self._call(spec, timeout, max_retries))

    async def traces(
        self,
        copier_id: str,
        *,
        follower: str | None = None,
        code: TraceCode | None = None,
        result: TraceResult | None = None,
        cursor: str | None = None,
        limit: int | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> CopyTracePage:
        """A page of the copier's Copy trace, newest Master fill first. Pass the page's `next`
        as `cursor` for the next (older) page."""
        params = query(follower=follower, code=code, result=result, cursor=cursor, limit=limit)
        spec = control_read("copy_traces", copier_path(copier_id, "/traces"), params)
        return cast(CopyTracePage, await self._call(spec, timeout, max_retries))

    async def trace(
        self,
        copier_id: str,
        trace_id: str,
        *,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> CopyTraceDetail:
        """One copy with its steps and their timings."""
        path = copier_path(copier_id, f"/traces/{id_segment('trace', trace_id)}")
        spec = control_read("copy_trace", path)
        return cast(CopyTraceDetail, await self._call(spec, timeout, max_retries))

    async def scorecard(
        self,
        copier_id: str,
        *,
        days: int | None = None,
        follower: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> CopierScorecard:
        """How the copier did over its last `days`, for every Follower or one."""
        params = query(days=days, follower=follower)
        spec = control_read("copier_scorecard", copier_path(copier_id, "/scorecard"), params)
        return cast(CopierScorecard, await self._call(spec, timeout, max_retries))


class Rules:
    """Automation rules: `client.rules`, its calls awaited. Every call is for the key's workspace.

    Reads are tried again like any read, and `preview` is a POST that stores nothing and is
    retried like a read. A change (create, update, delete, lift_lock, apply_preset, clone) is
    sent once and never repeated: if it raises APIConnectionError, or Unavailable with code
    control_unavailable, the change may have been made, so read the rule before sending it
    again. Lifting a lock can answer Unavailable with code host_unavailable: the lock's state is
    unknown, so read the rule before trying again. Answers are the API's JSON as it came.
    """

    def __init__(self, requester: _Requester) -> None:
        self._requester = requester

    async def _call(self, spec: Spec, timeout: float | None, max_retries: int | None) -> Any:
        return await self._requester.call(spec, timeout, max_retries, CONTROL_TIMEOUT)

    async def list(
        self,
        *,
        account: str | None = None,
        scope: RuleScope | None = None,
        status: RuleQueryStatus | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> RuleList:
        """Every rule of the key's workspace, oldest first, with its definition, summary and
        state. Filter by account, scope or status. A foreign account raises NotFound."""
        params = query(account=account, scope=scope, status=status)
        spec = control_read("list_rules", RULES, params)
        return cast(RuleList, await self._call(spec, timeout, max_retries))

    async def create(self, body: CreateRule, *, timeout: float | None = None) -> RuleSaved:
        """Make a rule on one account of the key's workspace. Its template and definition are
        checked against the account's other rules; an account holds at most 30 rules. A new rule
        starts at once (or as a dry run with `monitor_only`) and is pushed to the account's
        host."""
        spec = control_change("create_rule", "POST", RULES, body)
        return cast(RuleSaved, await self._call(spec, timeout, None))

    async def preview(
        self,
        body: PreviewRule,
        *,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> RulePreview:
        """Check a definition as saving it would, for its template and against the account's
        other rules, and say it in words. Stores nothing. An unknown template or account is
        refused; a definition with the wrong shape or failing checks answers 200 with `errors`,
        keyed by path such as `stages.0.when.value`."""
        spec = control_read("preview_rule", f"{RULES}/preview", method="POST", body=body)
        return cast(RulePreview, await self._call(spec, timeout, max_retries))

    async def status(
        self,
        *,
        account: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> RuleStatusList:
        """How the workspace's rules stand now: for each account with rules (or only the one
        `account` names), its engine's live answer with connection, currency, balance, equity,
        kill switch, each rule's state, meters and lock. An account whose host doesn't answer is
        shown as stored, with `answered: false` and empty figures."""
        params = query(account=account)
        spec = control_read("rule_status", f"{RULES}/status", params)
        return cast(RuleStatusList, await self._call(spec, timeout, max_retries))

    async def get(
        self, rule_id: str, *, timeout: float | None = None, max_retries: int | None = None
    ) -> RuleShown:
        """One rule of the key's workspace, by its id."""
        spec = control_read("rule", rule_path(rule_id))
        return cast(RuleShown, await self._call(spec, timeout, max_retries))

    async def update(
        self, rule_id: str, body: UpdateRule, *, timeout: float | None = None
    ) -> RuleSaved:
        """Rename a rule, edit its definition, turn it on or off, or switch its dry run. Its
        template stays; a saved rule can't switch between positions and the whole account. The
        change is pushed to the account's host and the answer includes any warnings. Sending the
        same values changes nothing."""
        spec = control_change("update_rule", "PATCH", rule_path(rule_id), body)
        return cast(RuleSaved, await self._call(spec, timeout, None))

    async def delete(self, rule_id: str, *, timeout: float | None = None) -> RuleDeleted:
        """Delete a rule from the workspace. A rule that holds a lock on its account can't be
        deleted: lift its lock first (`Conflict`). Its executions stay in the Execution log."""
        spec = control_change("delete_rule", "DELETE", rule_path(rule_id))
        return cast(RuleDeleted, await self._call(spec, timeout, None))

    async def lift_lock(
        self, rule_id: str, body: LiftRule, *, timeout: float | None = None
    ) -> RuleLifted:
        """Lift the lock this rule holds on its account, sending `{"confirm": True}`. Trading
        opens again at once if no other lock is held; the rule is suspended until its next reset
        (for a session rule, until the closed window ends), and a `max_drawdown` rule restarts
        from the current equity. The caller confirms: the SDK never fills `confirm` in. A rule
        that holds no lock raises `Conflict`; a host that does not answer raises `Unavailable`
        (`host_unavailable`) with the lock's state unknown, so read the rule before trying
        again."""
        spec = control_change("lift_rule_lock", "POST", rule_path(rule_id, "/lift"), body)
        return cast(RuleLifted, await self._call(spec, timeout, None))

    async def presets(
        self, *, timeout: float | None = None, max_retries: int | None = None
    ) -> RulePackList:
        """The ready-made packs of account rules, with the numbers each takes and the rules it
        makes, built with nothing filled in."""
        spec = control_read("list_rule_presets", f"{RULES}/presets")
        return cast(RulePackList, await self._call(spec, timeout, max_retries))

    async def apply_preset(
        self, pack: str, body: ApplyRulePreset, *, timeout: float | None = None
    ) -> RuleSavedAll:
        """Make the pack's rules on every account named, all or none. Fill the pack's `inputs`;
        every value must be above 0. Each rule starts live (or as a dry run with `monitor_only`)
        and is pushed to its host."""
        path = f"{RULES}/presets/{id_segment('pack', pack)}/apply"
        spec = control_change("apply_rule_preset", "POST", path, body)
        return cast(RuleSavedAll, await self._call(spec, timeout, None))

    async def clone(self, body: CloneRules, *, timeout: float | None = None) -> RuleSavedAll:
        """Copy rules of the workspace to other accounts, each turned on or paused as it is (or
        as `monitor_only` says). Copies keep their definitions; all or none are made."""
        spec = control_change("clone_rules", "POST", f"{RULES}/clone", body)
        return cast(RuleSavedAll, await self._call(spec, timeout, None))

    async def executions(
        self,
        *,
        account: str | None = None,
        rule: str | None = None,
        outcome: RuleOutcome | None = None,
        since: str | None = None,
        cursor: str | None = None,
        limit: int | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> RuleExecutionPage:
        """A page of the workspace's Execution log, newest first, kept 90 days. Filter by
        account, rule, outcome or start time, and pass the page's `next` as `cursor` for the
        next, older page."""
        params = query(
            account=account, rule=rule, outcome=outcome, since=since, cursor=cursor, limit=limit
        )
        spec = control_read("list_rule_executions", f"{RULES}/executions", params)
        return cast(RuleExecutionPage, await self._call(spec, timeout, max_retries))

    async def execution(
        self, execution_id: str, *, timeout: float | None = None, max_retries: int | None = None
    ) -> RuleExecutionShown:
        """One execution from the workspace's Execution log, by its `id` (not its `execution`
        token)."""
        path = f"{RULES}/executions/{id_segment('execution', execution_id)}"
        spec = control_read("rule_execution", path)
        return cast(RuleExecutionShown, await self._call(spec, timeout, max_retries))


class Webhooks:
    """Webhook endpoints: `client.webhooks`, its calls awaited. Every call is for the key's
    workspace.

    Reads are tried again like any read. A change is sent once and never repeated: if it raises
    APIConnectionError, or Unavailable with code control_unavailable, it may have been made, so
    read the webhook before sending it again. Answers never carry the signing secret, which is
    only in the dashboard.
    """

    def __init__(self, requester: _Requester) -> None:
        self._requester = requester

    async def list(
        self, *, timeout: float | None = None, max_retries: int | None = None
    ) -> WebhookList:
        """Every webhook, oldest first, in `webhooks`."""
        spec = control_read("list_webhooks", WEBHOOKS)
        return cast(WebhookList, await self._requester.call(spec, timeout, max_retries))

    async def get(
        self, webhook_id: str, *, timeout: float | None = None, max_retries: int | None = None
    ) -> Webhook:
        """One webhook, with its health and delivery counts."""
        spec = control_read("webhook", webhook_path(webhook_id))
        return cast(Webhook, await self._requester.call(spec, timeout, max_retries))

    async def create(self, body: NewWebhook, *, timeout: float | None = None) -> Webhook:
        """Make a webhook, active. A workspace has at most 20."""
        spec = control_change("create_webhook", "POST", WEBHOOKS, body)
        return cast(Webhook, await self._requester.call(spec, timeout, None))

    async def update(
        self, webhook_id: str, body: ChangeWebhook, *, timeout: float | None = None
    ) -> Webhook:
        """Change any of `name`, `url`, `events` and `accounts`. A field left out keeps its
        value; `"accounts": None` opens the webhook to every account."""
        spec = control_change("update_webhook", "PATCH", webhook_path(webhook_id), body)
        return cast(Webhook, await self._requester.call(spec, timeout, None))

    async def delete(self, webhook_id: str, *, timeout: float | None = None) -> WebhookDeleted:
        """Delete a webhook, with its deliveries."""
        spec = control_change("delete_webhook", "DELETE", webhook_path(webhook_id))
        return cast(WebhookDeleted, await self._requester.call(spec, timeout, None))

    async def rotate_secret(self, webhook_id: str, *, timeout: float | None = None) -> Webhook:
        """Make a new signing secret; the previous one keeps signing for 24 hours."""
        path = webhook_path(webhook_id, "/rotate")
        spec = control_change("rotate_webhook_secret", "POST", path)
        return cast(Webhook, await self._requester.call(spec, timeout, None))

    async def pause(self, webhook_id: str, *, timeout: float | None = None) -> Webhook:
        """Pause a webhook: deliveries wait for the resume."""
        spec = control_change("pause_webhook", "POST", webhook_path(webhook_id, "/pause"))
        return cast(Webhook, await self._requester.call(spec, timeout, None))

    async def resume(self, webhook_id: str, *, timeout: float | None = None) -> Webhook:
        """Make a paused or auto-paused webhook active again, its failures back at 0."""
        spec = control_change("resume_webhook", "POST", webhook_path(webhook_id, "/resume"))
        return cast(Webhook, await self._requester.call(spec, timeout, None))

    async def test(
        self,
        webhook_id: str,
        body: WebhookTestRequest | None = None,
        *,
        timeout: float | None = None,
    ) -> WebhookTestOutcome:
        """Send a `webhook.test` event now, with one attempt, and answer once it is done. With
        `{"resume": True}`, a delivered test makes a paused webhook active again."""
        spec = control_change("test_webhook", "POST", webhook_path(webhook_id, "/test"), body)
        return cast(WebhookTestOutcome, await self._requester.call(spec, timeout, None))

    async def deliveries(
        self,
        webhook_id: str,
        *,
        event: str | None = None,
        account: str | None = None,
        status: DeliveryStatus | None = None,
        before: str | None = None,
        limit: int | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> WebhookDeliveryPage:
        """A page of the webhook's deliveries from the last 30 days, newest first. Pass the
        page's `next` as `before` for the next page."""
        params = query(event=event, account=account, status=status, before=before, limit=limit)
        spec = control_read("webhook_deliveries", webhook_path(webhook_id, "/deliveries"), params)
        return cast(WebhookDeliveryPage, await self._requester.call(spec, timeout, max_retries))

    async def delivery(
        self,
        webhook_id: str,
        delivery_id: str,
        *,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> WebhookDeliveryDetail:
        """One delivery with the payload sent and every attempt's answer."""
        spec = control_read("webhook_delivery", delivery_path(webhook_id, delivery_id))
        return cast(WebhookDeliveryDetail, await self._requester.call(spec, timeout, max_retries))

    async def replay_delivery(
        self, webhook_id: str, delivery_id: str, *, timeout: float | None = None
    ) -> WebhookDeliveryDetail:
        """Send a delivered or failed delivery's event again, as a new delivery."""
        path = delivery_path(webhook_id, delivery_id, "/replay")
        spec = control_change("replay_webhook_delivery", "POST", path)
        return cast(WebhookDeliveryDetail, await self._requester.call(spec, timeout, None))

    async def retry_delivery(
        self, webhook_id: str, delivery_id: str, *, timeout: float | None = None
    ) -> WebhookDeliveryDetail:
        """Make a pending or retrying delivery's next attempt now."""
        path = delivery_path(webhook_id, delivery_id, "/retry")
        spec = control_change("retry_webhook_delivery", "POST", path)
        return cast(WebhookDeliveryDetail, await self._requester.call(spec, timeout, None))


class Journal:
    """The trading Journal: `client.journal`. Every call is for the key's workspace.

    Reads are tried again like any read. A change is sent once and never repeated: if it raises
    APIConnectionError, or Unavailable with code control_unavailable, it may have been made, so
    read the trade or day before sending it again. Sending the same values again changes nothing.
    Updates write the trader's review and notes, never the trade at the broker.
    """

    def __init__(self, requester: _Requester) -> None:
        self._requester = requester

    async def trades(
        self,
        *,
        account: str | None = None,
        currency: str | None = None,
        symbol: str | None = None,
        side: JournalSide | None = None,
        outcome: JournalOutcome | None = None,
        playbook: str | None = None,
        tag: str | None = None,
        source: str | None = None,
        review: JournalReview | None = None,
        from_: str | None = None,
        to: str | None = None,
        tz: str | None = None,
        q: str | None = None,
        page: int | None = None,
        per_page: int | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> JournalTradePage:
        """A page of the trades that pass the filters, newest first, with the totals of all of
        them. `from_` and `to` are local dates (YYYY-MM-DD) in the time zone `tz`, UTC by default.
        `page` starts at 1 and `per_page` is 25 by default, 100 at most."""
        params = query(
            account=account,
            currency=currency,
            symbol=symbol,
            side=side,
            outcome=outcome,
            playbook=playbook,
            tag=tag,
            source=source,
            review=review,
            **{"from": from_},
            to=to,
            tz=tz,
            q=q,
            page=page,
            per_page=per_page,
        )
        spec = control_read("list_journal_trades", f"{JOURNAL}/trades", params)
        return cast(JournalTradePage, await self._requester.call(spec, timeout, max_retries))

    async def trade(
        self, trade_id: str, *, timeout: float | None = None, max_retries: int | None = None
    ) -> JournalTradeShown:
        """One trade in full: its fills, events, checklist, notes and copies."""
        spec = control_read("journal_trade", journal_trade_path(trade_id))
        return cast(JournalTradeShown, await self._requester.call(spec, timeout, max_retries))

    async def update_trade(
        self, trade_id: str, body: UpdateJournalTrade, *, timeout: float | None = None
    ) -> JournalTradeShown:
        """Change a trade's review: its playbook, checklist, grade, tags, notes, risk and whether
        it is reviewed. A field left out keeps its value, and a note is replaced whole."""
        path = journal_trade_path(trade_id)
        spec = control_change("update_journal_trade", "PATCH", path, body)
        return cast(JournalTradeShown, await self._requester.call(spec, timeout, None))

    async def stats(
        self,
        *,
        account: str | None = None,
        currency: str | None = None,
        symbol: str | None = None,
        side: JournalSide | None = None,
        outcome: JournalOutcome | None = None,
        playbook: str | None = None,
        tag: str | None = None,
        source: str | None = None,
        review: JournalReview | None = None,
        from_: str | None = None,
        to: str | None = None,
        tz: str | None = None,
        q: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> JournalStats:
        """The statistics of the closed trades that pass the filters. Money is None when they use
        more than one currency: filter by `account` or `currency`."""
        params = query(
            account=account,
            currency=currency,
            symbol=symbol,
            side=side,
            outcome=outcome,
            playbook=playbook,
            tag=tag,
            source=source,
            review=review,
            **{"from": from_},
            to=to,
            tz=tz,
            q=q,
        )
        spec = control_read("journal_stats", f"{JOURNAL}/stats", params)
        return cast(JournalStats, await self._requester.call(spec, timeout, max_retries))

    async def playbooks(
        self, *, timeout: float | None = None, max_retries: int | None = None
    ) -> JournalPlaybookList:
        """Every playbook with its checklist and the figures of the trades that used it."""
        spec = control_read("list_journal_playbooks", f"{JOURNAL}/playbooks")
        return cast(JournalPlaybookList, await self._requester.call(spec, timeout, max_retries))

    async def tags(
        self, *, timeout: float | None = None, max_retries: int | None = None
    ) -> JournalTagList:
        """Every tag. Use their ids to tag and filter trades."""
        spec = control_read("list_journal_tags", f"{JOURNAL}/tags")
        return cast(JournalTagList, await self._requester.call(spec, timeout, max_retries))

    async def day(
        self,
        date: str,
        *,
        account: str | None = None,
        tz: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> JournalDayShown:
        """One local date (YYYY-MM-DD): the trades that closed on it, what rules did, the routine
        and the notes. `account` filters the trades; the notes and routine are the workspace's."""
        params = query(account=account, tz=tz)
        spec = control_read("journal_day", journal_day_path(date), params)
        return cast(JournalDayShown, await self._requester.call(spec, timeout, max_retries))

    async def update_day(
        self,
        date: str,
        body: UpdateJournalDay,
        *,
        account: str | None = None,
        tz: str | None = None,
        timeout: float | None = None,
    ) -> JournalDayShown:
        """Write a date's premarket and debrief notes and check off its routine. A field left
        out keeps its value, and a note is replaced whole. `account` and `tz` shape the day it
        answers."""
        params = query(account=account, tz=tz)
        spec = control_change("update_journal_day", "PATCH", journal_day_path(date), body, params)
        return cast(JournalDayShown, await self._requester.call(spec, timeout, None))


class HostedEas:
    """Expert Advisors hosted on the workspace's MT5 and MT4 accounts: `client.hosted_eas`.

    To run an EA: `upload_files()`, then `attach()` (or `replace()` for a new build) with what it
    returned. From source, `compile()` and `download_compiled()` make the program first. A chart
    can't trade unless `allow_trading` is true on it.

    Reads are tried again like any read. A change is sent once and never repeated: if it raises
    APIConnectionError, or Unavailable with code host_unavailable or control_unavailable, it may
    have been made, so read the account with `get()` before sending it again. An account whose
    Hosted EAs aren't paid for raises PaymentRequired.
    """

    def __init__(self, requester: _Requester) -> None:
        self._requester = requester

    async def _call(self, spec: Spec, timeout: float | None, max_retries: int | None) -> Any:
        return await self._requester.call(spec, timeout, max_retries, CONTROL_TIMEOUT)

    async def list(
        self, *, timeout: float | None = None, max_retries: int | None = None
    ) -> EaAccountList:
        """The accounts that host EAs, and the eligible ones that could."""
        spec = control_read("list_hosted_eas", HOSTED_EAS)
        return cast(EaAccountList, await self._call(spec, timeout, max_retries))

    async def get(
        self, account: str, *, timeout: float | None = None, max_retries: int | None = None
    ) -> EaDetail:
        """One account's hosted EAs in full: status, files with their builds and charts, and
        indicators. The ids the other calls take are here."""
        spec = control_read("get_hosted_ea", hosted_ea_path(account))
        return cast(EaDetail, await self._call(spec, timeout, max_retries))

    async def logs(
        self,
        account: str,
        kind: EaLogKind,
        *,
        since_ms: int | None = None,
        current_run: bool | None = None,
        chart: str | None = None,
        problems_only: bool | None = None,
        limit: int | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> EaLogTail:
        """The newest lines of the terminal's Experts or Journal log, oldest first: 100 of them,
        or `limit` up to 300. `current_run=True` leaves out lines from before its last start."""
        params = ea_logs_query(since_ms, current_run, chart, problems_only, limit)
        spec = control_read("get_hosted_ea_logs", ea_logs_path(account, kind), params)
        return cast(EaLogTail, await self._call(spec, timeout, max_retries))

    async def create_compile_url(
        self, body: CreateEaCompileUrl, *, timeout: float | None = None
    ) -> EaCompileUrl:
        """A grant to compile source with for 15 minutes, as often as needed: pass the whole answer
        to `compile()`. The grant is a secret."""
        spec = control_change("create_ea_compile_url", "POST", EA_COMPILE_URL, body)
        return cast(EaCompileUrl, await self._call(spec, timeout, None))

    async def create_upload_url(
        self, account: str, body: CreateEaUploads, *, timeout: float | None = None
    ) -> EaUploadGrants:
        """A 30-minute upload grant for each file named by size and SHA-256. `upload_files()` calls
        this and sends the files too. The grants are secrets."""
        path = hosted_ea_path(account, "/uploads")
        spec = control_change("create_ea_upload_url", "POST", path, body)
        return cast(EaUploadGrants, await self._call(spec, timeout, None))

    async def attach(
        self, account: str, body: AttachHostedEa, *, timeout: float | None = None
    ) -> EaChange:
        """Attach an uploaded EA, with optional indicators, WebRequest URLs and charts. The answer's
        `file_id` is the new EA. A chart that doesn't name `allow_trading` can't trade."""
        path = hosted_ea_path(account, "/files")
        spec = control_change("attach_hosted_ea", "POST", path, body)
        return cast(EaChange, await self._call(spec, timeout, None))

    async def replace(
        self, account: str, file: str, body: EaReplace, *, timeout: float | None = None
    ) -> EaChange:
        """Replace an EA's build, keeping its charts, inputs and trading switches. Leave `urls` out
        to keep its WebRequest URLs; an empty list clears them."""
        path = ea_file_path(account, file, "/replace")
        spec = control_change("replace_hosted_ea", "POST", path, body)
        return cast(EaChange, await self._call(spec, timeout, None))

    async def rollback(
        self, account: str, file: str, body: EaRollback, *, timeout: float | None = None
    ) -> EaChange:
        """Put back a build from the EA's history, by `sha256`, or with `{}` the newest one."""
        path = ea_file_path(account, file, "/rollback")
        spec = control_change("rollback_hosted_ea", "POST", path, body)
        return cast(EaChange, await self._call(spec, timeout, None))

    async def update_urls(
        self, account: str, file: str, body: EaUrls, *, timeout: float | None = None
    ) -> EaChange:
        """Set every HTTPS origin the EA may call with WebRequest. The terminal restarts."""
        path = ea_file_path(account, file, "/urls")
        spec = control_change("update_hosted_ea_urls", "PUT", path, body)
        return cast(EaChange, await self._call(spec, timeout, None))

    async def delete(self, account: str, file: str, *, timeout: float | None = None) -> EaChange:
        """Delete an EA with its charts and any indicator no other EA uses. Open positions stay
        open."""
        spec = control_change("delete_hosted_ea", "DELETE", ea_file_path(account, file))
        return cast(EaChange, await self._call(spec, timeout, None))

    async def attach_chart(
        self, account: str, file: str, body: EaChartInput, *, timeout: float | None = None
    ) -> EaChange:
        """Attach an EA already on the account to another symbol and timeframe. The chart can't
        trade unless `allow_trading` is true."""
        path = ea_file_path(account, file, "/charts")
        spec = control_change("attach_hosted_ea_chart", "POST", path, body)
        return cast(EaChange, await self._call(spec, timeout, None))

    async def update_chart(
        self, account: str, chart: str, body: EaChartEdit, *, timeout: float | None = None
    ) -> EaChange:
        """Edit a chart. A field left out stays as it is, `"preset": None` takes the preset off, and
        `inputs` merges into the chart's inputs unless `replace_inputs` is true."""
        path = ea_chart_path(account, chart)
        spec = control_change("update_hosted_ea_chart", "PUT", path, body)
        return cast(EaChange, await self._call(spec, timeout, None))

    async def delete_chart(
        self, account: str, chart: str, *, timeout: float | None = None
    ) -> EaChange:
        """Take an EA off one chart. The EA and open positions stay."""
        path = ea_chart_path(account, chart)
        spec = control_change("delete_hosted_ea_chart", "DELETE", path)
        return cast(EaChange, await self._call(spec, timeout, None))

    async def update_auto_trading(
        self, account: str, body: EaAutoTrading, *, timeout: float | None = None
    ) -> EaChange:
        """Turn the whole terminal's AutoTrading on or off."""
        path = hosted_ea_path(account, "/autotrading")
        spec = control_change("update_hosted_ea_auto_trading", "PUT", path, body)
        return cast(EaChange, await self._call(spec, timeout, None))

    async def control(
        self, account: str, body: EaAction, *, timeout: float | None = None
    ) -> EaChange:
        """Pause, resume or restart the account's EAs. A pause lasts until `resume`."""
        path = hosted_ea_path(account, "/actions")
        spec = control_change("control_hosted_ea", "POST", path, body)
        return cast(EaChange, await self._call(spec, timeout, None))

    async def data_files(
        self, account: str, *, timeout: float | None = None, max_retries: int | None = None
    ) -> EaDataFiles:
        """The files in the terminal's `MQL5/Files` or `MQL4/Files` folder, up to 200."""
        spec = control_read("list_hosted_ea_data_files", hosted_ea_path(account, "/data-files"))
        return cast(EaDataFiles, await self._call(spec, timeout, max_retries))

    async def commit_data_file(
        self, account: str, body: EaDataFileCommit, *, timeout: float | None = None
    ) -> EaChange:
        """Put an uploaded data file in the terminal's `Files` folder, replacing one already there.
        `file` is the entry `upload_files()` returned with a `path` added."""
        path = hosted_ea_path(account, "/data-files")
        spec = control_change("commit_hosted_ea_data_file", "POST", path, body)
        return cast(EaChange, await self._call(spec, timeout, None))

    async def read_data_file(
        self,
        account: str,
        path: str,
        *,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> bytes:
        """One file's bytes, exactly as they are, 1 MiB at most. `path` is inside `Files`, such as
        `state/levels.csv`."""
        spec = control_read(
            "read_hosted_ea_data_file",
            hosted_ea_path(account, "/data-files/content"),
            data_file_query(path),
            returns_bytes=True,
        )
        return cast(bytes, await self._call(spec, timeout, max_retries))

    async def delete_data_file(
        self, account: str, path: str, *, timeout: float | None = None
    ) -> EaChange:
        """Delete one file from the terminal's `Files` folder."""
        spec = control_change(
            "delete_hosted_ea_data_file",
            "DELETE",
            hosted_ea_path(account, "/data-files/content"),
            query=data_file_query(path),
        )
        return cast(EaChange, await self._call(spec, timeout, None))

    async def upload_files(
        self, account: str, files: Iterable[EaFileToUpload], *, timeout: float | None = None
    ) -> EaUploaded:
        """Upload programs, or one data file on its own, and have each scanned. Nothing is attached
        yet: pass `upload` and the entries of `files` to `attach()`, `replace()` or
        `commit_data_file()`.

        Asks for the grants, then sends the files one at a time, each once and with its own grant,
        never the API key. A refused file raises (InvalidRequest with code `malware`, say) and the
        rest aren't sent. `timeout` is for each request."""
        upload = Upload(files)
        grants = await self.create_upload_url(account, {"files": upload.requested}, timeout=timeout)
        scans = [
            cast(EaFileScan, await self._call(spec, timeout, None)) for spec in upload.specs(grants)
        ]
        return upload.result(grants, scans)

    async def compile(
        self,
        sources: Iterable[EaSourceFile],
        *,
        platform: Literal["mt5", "mt4"] | None = None,
        grant: EaCompileUrl | None = None,
        entry_file: str | None = None,
        timeout: float | None = None,
    ) -> EaCompileResult:
        """Compile MQL5 or MQL4 source. Name the `platform` to have a grant made, or pass the answer
        of `create_compile_url()` as `grant` to use one for many compiles. `entry_file` names the
        program when the source has several.

        Source with errors is an answer, not an exception: `status` is "failed" and `diagnostics`
        says where. The source is sent once, with the grant and never the API key. An expired grant
        raises AuthenticationError with code `expired_grant`. `timeout` is for each request."""
        check_grant_source(platform, grant)
        form = compile_form(sources, entry_file)
        if platform is not None:
            grant = await self.create_compile_url({"platform": platform}, timeout=timeout)
        return cast(EaCompileResult, await self._call(compile_spec(form, grant), timeout, None))

    async def download_compiled(
        self, download_url: str, *, timeout: float | None = None, max_retries: int | None = None
    ) -> bytes:
        """The compiled program's bytes, from the `download_url` that `compile()` answered. It works
        for 15 minutes and then raises NotFound. No credential is sent: the URL itself is the
        secret. The SDK keeps it out of its errors, but httpx logs every request's URL at INFO."""
        return cast(bytes, await self._call(download_spec(download_url), timeout, max_retries))


ORDER_FIELDS = (
    "symbol",
    "type",
    "volume",
    "type_filling",
    "price",
    "stoplimit",
    "sl",
    "tp",
    "deviation",
    "type_time",
    "expiration",
    "magic",
    "comment",
)


def order_fields(arguments: dict[str, Any]) -> dict[str, Any]:
    """An order's body from a method's arguments: the API's field names, as they are."""
    return {name: arguments[name] for name in ORDER_FIELDS}


# Tasks a wait() stopped waiting for: canceled but not awaited, since a lookup's cleanup may
# be slow and awaiting could swallow the caller's own cancellation. Kept until they end, so
# they aren't collected while running.
_abandoned: set[asyncio.Future[Any]] = set()


def abandon(task: asyncio.Future[Any]) -> None:
    def ended(task: asyncio.Future[Any]) -> None:
        _abandoned.discard(task)
        if not task.cancelled():
            # Retrieve it so asyncio never logs "Task exception was never retrieved".
            task.exception()

    task.cancel()
    _abandoned.add(task)
    task.add_done_callback(ended)
