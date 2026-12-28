"""The asynchronous Partner API client: the same calls as BrokersocketPartners, awaited."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from types import TracebackType
from typing import cast

import httpx

from ._control import WEBHOOKS, delivery_path, webhook_path
from ._http import (
    DEFAULT_MAX_RETRIES,
    DEFAULT_RETRY_DEADLINE,
    options,
)
from ._partners import (
    ACCOUNTS,
    CAPACITY,
    PARTNER_BASE_URL,
    PARTNER_KEY_ENV,
    accounts_query,
    brokers_path,
    deliveries_query,
    partner_account_path,
    partner_change,
    partner_create,
    partner_read,
    servers_query,
)
from .aio import _Requester  # pyright: ignore[reportPrivateUsage]
from .types import (
    PartnerAccount,
    PartnerAccountCreate,
    PartnerAccountDeleted,
    PartnerAccountList,
    PartnerAccountStatus,
    PartnerAccountUpdate,
    PartnerCapacity,
    PartnerCredentialsUpdate,
    PartnerDeliveryDetail,
    PartnerDeliveryPage,
    PartnerDeliveryState,
    PartnerPlatform,
    PartnerServerCheck,
    PartnerServerList,
    PartnerWebhook,
    PartnerWebhookCreate,
    PartnerWebhookDeleted,
    PartnerWebhookList,
    PartnerWebhookUpdate,
    PartnerWebhookWithSecret,
)

__all__ = [
    "Accounts",
    "AsyncBrokersocketPartners",
    "Brokers",
    "Webhooks",
]


class AsyncBrokersocketPartners:
    """An asyncio client for the Partner API. Its calls are those of BrokersocketPartners,
    awaited.

    `api_key` defaults to the BROKERSOCKET_PARTNER_KEY environment variable, never the
    workspace's BROKERSOCKET_API_KEY. `base_url` defaults to https://partners.brokersocket.com.
    The other options are those of AsyncBrokersocket: `timeout` is per attempt, in seconds, and
    a call that fails in a way worth repeating is tried again up to `max_retries` times within
    `retry_deadline` seconds. Every change but `accounts.create` is sent once and never repeated.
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
        opts = options(
            api_key,
            base_url,
            timeout,
            max_retries,
            retry_deadline,
            _clock,
            _random,
            key_env=PARTNER_KEY_ENV,
            default_base_url=PARTNER_BASE_URL,
        )
        self._owns_http = http_client is None
        self._requester = _Requester(
            opts, http_client or httpx.AsyncClient(), _sleep or asyncio.sleep
        )
        self.accounts = Accounts(self._requester)
        self.brokers = Brokers(self._requester)
        self.webhooks = Webhooks(self._requester)

    async def capacity(
        self, *, timeout: float | None = None, max_retries: int | None = None
    ) -> PartnerCapacity:
        """How many account slots your organization has, uses and has left, and each
        environment's account count."""
        spec = partner_read("get_capacity", CAPACITY)
        return cast(PartnerCapacity, await self._requester.call(spec, timeout, max_retries))

    async def close(self) -> None:
        """Close the HTTP connections, unless the client was given its own http_client."""
        if self._owns_http:
            await self._requester.http.aclose()

    async def __aenter__(self) -> AsyncBrokersocketPartners:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.close()

    def __repr__(self) -> str:
        return f"AsyncBrokersocketPartners(base_url={self._requester.options.base_url!r})"


class Accounts:
    """Accounts connected under the partner key: `client.accounts`."""

    def __init__(self, requester: _Requester) -> None:
        self._requester = requester

    async def create(
        self,
        body: PartnerAccountCreate,
        *,
        idempotency_key: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> PartnerAccount:
        """Connect an account and log its terminal in.

        The call sends an `Idempotency-Key` of 1 to 255 printable ASCII characters: one is made
        when left out, and the same key goes on every retry. It is safe to send again with the
        same key after a no answer, an unknown 5xx, `environment_unavailable` or
        `server_check_unavailable`: the API answers the account it made, or connects it if it
        was not kept. If an attempt may have been received and no answer settles it, the call
        raises `OutcomeUnknown` with the key. Other refusals are raised at once.
        """
        spec = partner_create("create_account", body, idempotency_key)
        return cast(PartnerAccount, await self._requester.trade(spec, timeout, max_retries))

    async def list(
        self,
        *,
        external_user_id: str | None = None,
        external_account_id: str | None = None,
        status: PartnerAccountStatus | None = None,
        read_only: bool | None = None,
        limit: int | None = None,
        cursor: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> PartnerAccountList:
        """One page of accounts, newest first. Pass the page's `next_cursor` as `cursor` for the
        next page."""
        params = accounts_query(
            external_user_id, external_account_id, status, read_only, limit, cursor
        )
        spec = partner_read("list_accounts", ACCOUNTS, params)
        return cast(PartnerAccountList, await self._requester.call(spec, timeout, max_retries))

    async def get(
        self, account_id: str, *, timeout: float | None = None, max_retries: int | None = None
    ) -> PartnerAccount:
        """One account, by its `account_id`."""
        spec = partner_read("get_account", partner_account_path(account_id))
        return cast(PartnerAccount, await self._requester.call(spec, timeout, max_retries))

    async def update(
        self,
        account_id: str,
        body: PartnerAccountUpdate,
        *,
        timeout: float | None = None,
    ) -> PartnerAccount:
        """Change an account's `label`, `external_account_id` or `external_user_id`. A field left
        out keeps its value; `None` clears `label` or `external_account_id`. Nothing is sent to
        the account's server and it does not log in again."""
        path = partner_account_path(account_id)
        spec = partner_change("update_account", "PATCH", path, body)
        return cast(PartnerAccount, await self._requester.call(spec, timeout, None))

    async def update_credentials(
        self, account_id: str, password: str, *, timeout: float | None = None
    ) -> PartnerAccount:
        """Send a new password (trading or investor) and log the account in again."""
        body: PartnerCredentialsUpdate = {"password": password}
        path = partner_account_path(account_id, "/credentials")
        spec = partner_change("update_account_credentials", "PUT", path, body)
        return cast(PartnerAccount, await self._requester.call(spec, timeout, None))

    async def start(self, account_id: str, *, timeout: float | None = None) -> PartnerAccount:
        """Start a stopped account, logging it in with the password the service holds."""
        path = partner_account_path(account_id, "/start")
        spec = partner_change("start_account", "POST", path)
        return cast(PartnerAccount, await self._requester.call(spec, timeout, None))

    async def stop(self, account_id: str, *, timeout: float | None = None) -> PartnerAccount:
        """Stop an account: it keeps its slot and its password."""
        path = partner_account_path(account_id, "/stop")
        spec = partner_change("stop_account", "POST", path)
        return cast(PartnerAccount, await self._requester.call(spec, timeout, None))

    async def restart(self, account_id: str, *, timeout: float | None = None) -> PartnerAccount:
        """Log a running account out and in again. An account not running raises Conflict."""
        path = partner_account_path(account_id, "/restart")
        spec = partner_change("restart_account", "POST", path)
        return cast(PartnerAccount, await self._requester.call(spec, timeout, None))

    async def delete(
        self, account_id: str, *, timeout: float | None = None
    ) -> PartnerAccountDeleted:
        """Delete an account and free its slot. The answer's `status` is "deleted" once the
        server confirmed the password is gone, or "deleting" while it still holds its slot."""
        spec = partner_change("delete_account", "DELETE", partner_account_path(account_id))
        return cast(PartnerAccountDeleted, await self._requester.call(spec, timeout, None))


class Brokers:
    """Broker server search and checks: `client.brokers`."""

    def __init__(self, requester: _Requester) -> None:
        self._requester = requester

    async def servers(
        self,
        platform: PartnerPlatform,
        *,
        q: str | None = None,
        limit: int | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> PartnerServerList:
        """The catalogued MT5 or MT4 servers whose name or company holds `q`."""
        params = servers_query(q, limit)
        spec = partner_read("list_broker_servers", brokers_path(platform, "/servers"), params)
        return cast(PartnerServerList, await self._requester.call(spec, timeout, max_retries))

    async def check_server(
        self,
        platform: PartnerPlatform,
        server: str,
        *,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> PartnerServerCheck:
        """Ask MetaQuotes whether it lists a server name for MT5 or MT4. `available` is None when
        it could not be asked, with names it may have been meant as in `suggestions`."""
        body = {"server": server}
        path = brokers_path(platform, "/servers/check")
        spec = partner_read("check_broker_server", path, method="POST", body=body)
        return cast(PartnerServerCheck, await self._requester.call(spec, timeout, max_retries))


class Webhooks:
    """Partner webhook endpoints and deliveries: `client.webhooks`.

    Reads are tried again like any read. A change is sent once and never repeated: if it raises
    APIConnectionError or a 5xx (APIError), its outcome is uncertain and it may have been made,
    so read the endpoint or delivery before sending it again. A webhook change never fails with
    environment_unavailable or outcome_unknown. Only create and rotate answer a signing `secret`.
    """

    def __init__(self, requester: _Requester) -> None:
        self._requester = requester

    async def list(
        self, *, timeout: float | None = None, max_retries: int | None = None
    ) -> PartnerWebhookList:
        """Every webhook endpoint of your organization, in `webhooks`."""
        spec = partner_read("list_webhooks", WEBHOOKS)
        return cast(PartnerWebhookList, await self._requester.call(spec, timeout, max_retries))

    async def create(
        self, body: PartnerWebhookCreate, *, timeout: float | None = None
    ) -> PartnerWebhookWithSecret:
        """Make a webhook endpoint. The answer carries its signing `secret`, shown only here and
        on rotate."""
        spec = partner_change("create_webhook", "POST", WEBHOOKS, body)
        return cast(PartnerWebhookWithSecret, await self._requester.call(spec, timeout, None))

    async def get(
        self, webhook_id: str, *, timeout: float | None = None, max_retries: int | None = None
    ) -> PartnerWebhook:
        """One webhook endpoint."""
        spec = partner_read("get_webhook", webhook_path(webhook_id))
        return cast(PartnerWebhook, await self._requester.call(spec, timeout, max_retries))

    async def update(
        self,
        webhook_id: str,
        body: PartnerWebhookUpdate,
        *,
        timeout: float | None = None,
    ) -> PartnerWebhook:
        """Change any of `name`, `url` and `events`. A field left out keeps its value."""
        spec = partner_change("update_webhook", "PATCH", webhook_path(webhook_id), body)
        return cast(PartnerWebhook, await self._requester.call(spec, timeout, None))

    async def delete(
        self, webhook_id: str, *, timeout: float | None = None
    ) -> PartnerWebhookDeleted:
        """Delete a webhook endpoint with its deliveries."""
        spec = partner_change("delete_webhook", "DELETE", webhook_path(webhook_id))
        return cast(PartnerWebhookDeleted, await self._requester.call(spec, timeout, None))

    async def rotate(
        self, webhook_id: str, *, timeout: float | None = None
    ) -> PartnerWebhookWithSecret:
        """Make a new signing secret. The previous one keeps signing for 24 hours."""
        spec = partner_change("rotate_webhook", "POST", webhook_path(webhook_id, "/rotate"))
        return cast(PartnerWebhookWithSecret, await self._requester.call(spec, timeout, None))

    async def pause(self, webhook_id: str, *, timeout: float | None = None) -> PartnerWebhook:
        """Pause a webhook endpoint: new events are not kept for it."""
        spec = partner_change("pause_webhook", "POST", webhook_path(webhook_id, "/pause"))
        return cast(PartnerWebhook, await self._requester.call(spec, timeout, None))

    async def resume(self, webhook_id: str, *, timeout: float | None = None) -> PartnerWebhook:
        """Make a paused or auto-paused endpoint active again."""
        spec = partner_change("resume_webhook", "POST", webhook_path(webhook_id, "/resume"))
        return cast(PartnerWebhook, await self._requester.call(spec, timeout, None))

    async def test(self, webhook_id: str, *, timeout: float | None = None) -> PartnerDeliveryDetail:
        """Send a `webhook.test` event now and answer the delivery once it was tried."""
        spec = partner_change("test_webhook", "POST", webhook_path(webhook_id, "/test"))
        return cast(PartnerDeliveryDetail, await self._requester.call(spec, timeout, None))

    async def deliveries(
        self,
        webhook_id: str,
        *,
        state: PartnerDeliveryState | None = None,
        event_type: str | None = None,
        account_id: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> PartnerDeliveryPage:
        """A page of the endpoint's deliveries, newest first. Pass the page's `next_cursor` as
        `cursor` for the next page."""
        params = deliveries_query(state, event_type, account_id, limit, cursor)
        path = webhook_path(webhook_id, "/deliveries")
        spec = partner_read("list_webhook_deliveries", path, params)
        return cast(PartnerDeliveryPage, await self._requester.call(spec, timeout, max_retries))

    async def delivery(
        self,
        webhook_id: str,
        delivery_id: str,
        *,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> PartnerDeliveryDetail:
        """One delivery with its payload and every attempt's answer."""
        spec = partner_read("get_webhook_delivery", delivery_path(webhook_id, delivery_id))
        return cast(PartnerDeliveryDetail, await self._requester.call(spec, timeout, max_retries))

    async def replay(
        self, webhook_id: str, delivery_id: str, *, timeout: float | None = None
    ) -> PartnerDeliveryDetail:
        """Send a delivered or failed delivery's event again as a new delivery."""
        path = delivery_path(webhook_id, delivery_id, "/replay")
        spec = partner_change("replay_webhook_delivery", "POST", path)
        return cast(PartnerDeliveryDetail, await self._requester.call(spec, timeout, None))
