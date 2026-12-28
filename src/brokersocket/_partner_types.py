"""The Partner API's request and answer types, written by hand: the Partner API is not in the
OpenAPI document, which describes the workspace API. Fields are named as the API sends them, and
`brokersocket.types` exports every type here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal, TypeAlias, TypedDict

if TYPE_CHECKING:
    from typing_extensions import NotRequired

PartnerPlatform: TypeAlias = Literal["mt5", "mt4"]

PartnerAccountStatus: TypeAlias = (
    Literal[
        "starting",
        "connected",
        "disconnected",
        "auth_failed",
        "stopped",
        "error",
        "deleting",
    ]
    | str
)
PartnerAccountStatusReason: TypeAlias = (
    Literal[
        "credentials_required",
        "server_not_found",
        "login_unknown",
        "refused",
        "broker_refused",
        "unsupported",
        "unknown_status",
    ]
    | str
)
PartnerTradeDisabledReason: TypeAlias = Literal["read_only", "broker_disabled"] | str


class PartnerAccount(TypedDict):
    """One account connected under the partner key, as the Partner API sends it."""

    account_id: str
    platform: PartnerPlatform | str
    region: str
    server: str
    login: str
    external_user_id: str
    external_account_id: str | None
    label: str | None
    status: PartnerAccountStatus
    status_reason: PartnerAccountStatusReason | None
    status_detail: str | None
    read_only: bool | None
    trade_allowed: bool | None
    trade_disabled_reason: PartnerTradeDisabledReason | None
    last_heartbeat_at: str | None
    created_at: str
    updated_at: str


class PartnerCredentials(TypedDict):
    """The broker login to connect an account with. `password` is the trading (master) or the
    investor (read-only) password."""

    type: Literal["mt_password"]
    server: str
    login: str
    password: str


class PartnerAccountCreate(TypedDict):
    """The body of `accounts.create()`."""

    platform: PartnerPlatform
    external_user_id: str
    credentials: PartnerCredentials
    external_account_id: NotRequired[str | None]
    label: NotRequired[str | None]


class PartnerAccountUpdate(TypedDict, total=False):
    """The body of `accounts.update()` (PATCH). A field left out keeps its value; `None` clears
    `label` or `external_account_id`."""

    label: str | None
    external_account_id: str | None
    external_user_id: str


class PartnerCredentialsUpdate(TypedDict):
    """The body `accounts.update_credentials()` sends with the new password."""

    password: str


class PartnerAccountList(TypedDict):
    """One page of accounts, newest first. `next_cursor` is None on the last page."""

    accounts: list[PartnerAccount]
    next_cursor: str | None


class PartnerAccountDeleted(TypedDict):
    """The answer of `accounts.delete()`: gone, or still being removed."""

    account_id: str
    status: Literal["deleted", "deleting"] | str


class PartnerServer(TypedDict):
    """One server in a broker catalogue."""

    server: str
    company: str | None


class PartnerServerList(TypedDict):
    servers: list[PartnerServer]


class PartnerServerCheck(TypedDict):
    """Whether MetaQuotes lists a server name; `available` is None when it could not be asked."""

    server: str
    available: bool | None
    suggestions: list[str]


PartnerEnvironmentStatus: TypeAlias = Literal["requested", "provisioning", "active"] | str


class PartnerCapacityEnvironment(TypedDict):
    region: str
    status: PartnerEnvironmentStatus
    accounts: int


class PartnerCapacity(TypedDict):
    """How many account slots the organization has, uses and has left."""

    committed_slots: int
    slots_used: int
    slots_available: int
    environments: list[PartnerCapacityEnvironment]


# The Partner API's webhook events, in the catalogue's order.
PartnerEventType: TypeAlias = (
    Literal[
        "account.connected",
        "account.status",
        "account.disconnected",
        "account.reconnected",
        "account.deleted",
        "history.ready",
        "deal.created",
        "request.settled",
        "order.closed",
        "kill_switch.engaged",
        "kill_switch.lifted",
        "partner.slots_low",
    ]
    | str
)
PartnerEventPatternParam: TypeAlias = Literal[
    "*",
    "account.connected",
    "account.status",
    "account.disconnected",
    "account.reconnected",
    "account.deleted",
    "history.ready",
    "deal.created",
    "request.settled",
    "order.closed",
    "kill_switch.engaged",
    "kill_switch.lifted",
    "partner.slots_low",
]
PartnerWebhookStatus: TypeAlias = Literal["active", "paused", "auto_paused"] | str


class PartnerWebhook(TypedDict):
    """A partner webhook endpoint. Answers other than create and rotate never carry `secret`."""

    id: str
    name: str
    url: str
    events: list[PartnerEventType]
    status: PartnerWebhookStatus
    secret_hint: str
    previous_secret_expires_at: str | None
    last_failure: str | None
    created_at: str


class PartnerWebhookWithSecret(PartnerWebhook):
    """A webhook endpoint with its signing secret: only create and rotate answer this."""

    secret: str


class PartnerWebhookList(TypedDict):
    webhooks: list[PartnerWebhook]


class PartnerWebhookCreate(TypedDict):
    """The body of `webhooks.create()`."""

    name: str
    url: str
    events: list[PartnerEventPatternParam]


class PartnerWebhookUpdate(TypedDict, total=False):
    """The body of `webhooks.update()` (PATCH). A field left out keeps its value."""

    name: str
    url: str
    events: list[PartnerEventPatternParam]


class PartnerWebhookDeleted(TypedDict):
    id: str
    status: Literal["deleted"] | str


PartnerDeliveryState: TypeAlias = Literal["pending", "retrying", "delivered", "failed"] | str


class PartnerDelivery(TypedDict):
    """One webhook delivery, as the Partner API sends it."""

    id: str
    endpoint_id: str
    event_id: str
    event_type: str
    account_id: str | None
    external_user_id: str | None
    state: PartnerDeliveryState
    http_status: int | None
    error: str | None
    latency_ms: int | None
    at: str
    test: bool
    replay_of: str | None
    next_attempt_at: str | None


class PartnerDeliveryPage(TypedDict):
    """One page of deliveries, newest first. `next_cursor` is None on the last page."""

    deliveries: list[PartnerDelivery]
    next_cursor: str | None


class PartnerDeliveryAttempt(TypedDict):
    """One attempt to deliver an event to an endpoint."""

    number: int
    at: str
    status: int | None
    error: str | None
    latency_ms: int
    response_body: str


class PartnerDeliveryDetail(PartnerDelivery):
    """One delivery with the JSON body sent and every attempt's answer, newest first."""

    payload: dict[str, Any]
    attempts: list[PartnerDeliveryAttempt]


class PartnerEventAccount(TypedDict):
    """The account a partner webhook event is about."""

    account_id: str
    external_user_id: str
    external_account_id: str | None
    platform: PartnerPlatform | str
    region: str
    server: str
    login: str


class PartnerEvent(TypedDict):
    """A partner webhook event's envelope. `account` is None on `partner.slots_low` and tests."""

    id: str
    type: PartnerEventType
    created_at: str
    account: PartnerEventAccount | None
    data: dict[str, Any]
