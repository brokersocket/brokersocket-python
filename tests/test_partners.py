"""The Partner API client: every call's method, path, query, body and headers, the account create's
keyed retries, changes sent once, PATCH nulls, error mappings and path escaping."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, cast

import httpx
import pytest

from brokersocket import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AsyncBrokersocketPartners,
    AuthenticationError,
    BrokersocketError,
    BrokersocketPartners,
    Conflict,
    InvalidRequest,
    NotFound,
    OutcomeUnknown,
    PaymentRequired,
    RateLimited,
    Unavailable,
)
from brokersocket.types import (
    PartnerAccount,
    PartnerAccountCreate,
    PartnerAccountStatus,
    PartnerAccountUpdate,
    PartnerDelivery,
    PartnerDeliveryDetail,
    PartnerEvent,
    PartnerEventType,
    PartnerPlatform,
    PartnerWebhook,
    PartnerWebhookCreate,
    PartnerWebhookUpdate,
    PartnerWebhookWithSecret,
)

from .fakes import (
    API_KEY,
    PARTNER_BASE_URL,
    PARTNER_KEY,
    Call,
    FakeTransport,
    answer_lost,
    connect_failed,
    respond,
    run_partners,
    scripted,
)

ACCOUNT_ID = "acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f"
WEBHOOK_ID = "wh_01j7k3m9qf2v8s5t6x4b0c1d2e"
DELIVERY_ID = "wdl_01j7k3m9qf2v8s5t6x4b0c1d2e"
KEY = "connect-usr_9481a-acct_4421"

ACCOUNT: PartnerAccount = {
    "account_id": ACCOUNT_ID,
    "platform": "mt5",
    "region": "london",
    "server": "Broker-Live",
    "login": "510293",
    "external_user_id": "usr_9481a",
    "external_account_id": "acct_4421",
    "label": "Primary Live",
    "status": "connected",
    "status_reason": None,
    "status_detail": None,
    "read_only": False,
    "trade_allowed": True,
    "trade_disabled_reason": None,
    "last_heartbeat_at": "2026-12-27T21:59:19.977Z",
    "created_at": "2026-12-27T21:50:02.114Z",
    "updated_at": "2026-12-27T21:50:09.870Z",
}
NEW_ACCOUNT: PartnerAccountCreate = {
    "platform": "mt5",
    "external_user_id": "usr_9481a",
    "external_account_id": "acct_4421",
    "label": "Primary Live",
    "credentials": {
        "type": "mt_password",
        "server": "Broker-Live",
        "login": "510293",
        "password": "s3cret-password",
    },
}
ACCOUNT_UPDATE: PartnerAccountUpdate = {
    "label": "Renamed",
    "external_account_id": None,
    "external_user_id": "usr_9481b",
}
ACCOUNT_DELETED = {"account_id": ACCOUNT_ID, "status": "deleted"}
WEBHOOK: PartnerWebhook = {
    "id": WEBHOOK_ID,
    "name": "Production",
    "url": "https://example.com/hooks",
    "events": ["account.connected", "deal.created"],
    "status": "active",
    "secret_hint": "k2Pw",
    "previous_secret_expires_at": None,
    "last_failure": None,
    "created_at": "2026-12-27T21:40:12.004Z",
}
WEBHOOK_SECRET: PartnerWebhookWithSecret = {**WEBHOOK, "secret": "whsec_test_secret"}
WEBHOOK_DELETED = {"id": WEBHOOK_ID, "status": "deleted"}
WEBHOOK_CREATE: PartnerWebhookCreate = {
    "name": "Production",
    "url": "https://example.com/hooks",
    "events": ["account.connected", "deal.created"],
}
WEBHOOK_UPDATE: PartnerWebhookUpdate = {"name": "Renamed", "events": ["*"]}
DELIVERY: PartnerDelivery = {
    "id": DELIVERY_ID,
    "endpoint_id": WEBHOOK_ID,
    "event_id": "evt_01j7k3m9qf2v8s5t6x4b0c1d2e",
    "event_type": "deal.created",
    "account_id": ACCOUNT_ID,
    "external_user_id": "usr_9481a",
    "state": "delivered",
    "http_status": 200,
    "error": None,
    "latency_ms": 118,
    "at": "2026-12-28T09:14:03.530Z",
    "test": False,
    "replay_of": None,
    "next_attempt_at": None,
}
DELIVERY_DETAIL: PartnerDeliveryDetail = {
    **DELIVERY,
    "payload": {"id": "evt_01j7k3m9qf2v8s5t6x4b0c1d2e", "type": "deal.created"},
    "attempts": [
        {
            "number": 1,
            "at": "2026-12-28T09:14:03.530Z",
            "status": 200,
            "error": None,
            "latency_ms": 118,
            "response_body": "ok",
        }
    ],
}
SERVER_LIST = {"servers": [{"server": "Broker-Live", "company": "Broker Ltd"}]}
SERVER_CHECK = {"server": "Broker-Live", "available": True, "suggestions": []}
CAPACITY = {
    "committed_slots": 20,
    "slots_used": 3,
    "slots_available": 17,
    "environments": [{"region": "london", "status": "active", "accounts": 3}],
}
EVENT: PartnerEvent = {
    "id": "evt_01j7k3m9qf2v8s5t6x4b0c1d2e",
    "type": "account.connected",
    "created_at": "2026-12-27T21:50:09.870Z",
    "account": {
        "account_id": ACCOUNT_ID,
        "external_user_id": "usr_9481a",
        "external_account_id": "acct_4421",
        "platform": "mt4",
        "region": "london",
        "server": "Broker-Live",
        "login": "510293",
    },
    "data": {"read_only": False, "trade_allowed": True},
}
EVENT_TYPE: PartnerEventType = "request.settled"
PLATFORM: PartnerPlatform = "mt4"
STATUS: PartnerAccountStatus = "connected"

# Each call: (call, method, path, body) and its successful answer (status, body).
CALLS: dict[str, tuple[Call, str, str, Any]] = {
    "accounts.create": (
        lambda c: c.accounts.create(NEW_ACCOUNT, idempotency_key=KEY),
        "POST",
        "/v1/accounts",
        NEW_ACCOUNT,
    ),
    "accounts.list": (
        lambda c: c.accounts.list(
            external_user_id="usr_9481a",
            external_account_id="acct_4421",
            status="connected",
            read_only=True,
            limit=10,
            cursor="cur_1",
        ),
        "GET",
        "/v1/accounts?external_user_id=usr_9481a&external_account_id=acct_4421"
        "&status=connected&read_only=true&limit=10&cursor=cur_1",
        None,
    ),
    "accounts.get": (
        lambda c: c.accounts.get(ACCOUNT_ID),
        "GET",
        f"/v1/accounts/{ACCOUNT_ID}",
        None,
    ),
    "accounts.update": (
        lambda c: c.accounts.update(ACCOUNT_ID, ACCOUNT_UPDATE),
        "PATCH",
        f"/v1/accounts/{ACCOUNT_ID}",
        ACCOUNT_UPDATE,
    ),
    "accounts.update_credentials": (
        lambda c: c.accounts.update_credentials(ACCOUNT_ID, "new-password"),
        "PUT",
        f"/v1/accounts/{ACCOUNT_ID}/credentials",
        {"password": "new-password"},
    ),
    "accounts.start": (
        lambda c: c.accounts.start(ACCOUNT_ID),
        "POST",
        f"/v1/accounts/{ACCOUNT_ID}/start",
        None,
    ),
    "accounts.stop": (
        lambda c: c.accounts.stop(ACCOUNT_ID),
        "POST",
        f"/v1/accounts/{ACCOUNT_ID}/stop",
        None,
    ),
    "accounts.restart": (
        lambda c: c.accounts.restart(ACCOUNT_ID),
        "POST",
        f"/v1/accounts/{ACCOUNT_ID}/restart",
        None,
    ),
    "accounts.delete": (
        lambda c: c.accounts.delete(ACCOUNT_ID),
        "DELETE",
        f"/v1/accounts/{ACCOUNT_ID}",
        None,
    ),
    "brokers.servers": (
        lambda c: c.brokers.servers("mt5", q="ICMarkets", limit=2),
        "GET",
        "/v1/brokers/mt5/servers?q=ICMarkets&limit=2",
        None,
    ),
    "brokers.check_server": (
        lambda c: c.brokers.check_server("mt5", "Broker-Live"),
        "POST",
        "/v1/brokers/mt5/servers/check",
        {"server": "Broker-Live"},
    ),
    "capacity": (lambda c: c.capacity(), "GET", "/v1/capacity", None),
    "webhooks.list": (lambda c: c.webhooks.list(), "GET", "/v1/webhooks", None),
    "webhooks.create": (
        lambda c: c.webhooks.create(WEBHOOK_CREATE),
        "POST",
        "/v1/webhooks",
        WEBHOOK_CREATE,
    ),
    "webhooks.get": (
        lambda c: c.webhooks.get(WEBHOOK_ID),
        "GET",
        f"/v1/webhooks/{WEBHOOK_ID}",
        None,
    ),
    "webhooks.update": (
        lambda c: c.webhooks.update(WEBHOOK_ID, WEBHOOK_UPDATE),
        "PATCH",
        f"/v1/webhooks/{WEBHOOK_ID}",
        WEBHOOK_UPDATE,
    ),
    "webhooks.delete": (
        lambda c: c.webhooks.delete(WEBHOOK_ID),
        "DELETE",
        f"/v1/webhooks/{WEBHOOK_ID}",
        None,
    ),
    "webhooks.rotate": (
        lambda c: c.webhooks.rotate(WEBHOOK_ID),
        "POST",
        f"/v1/webhooks/{WEBHOOK_ID}/rotate",
        None,
    ),
    "webhooks.pause": (
        lambda c: c.webhooks.pause(WEBHOOK_ID),
        "POST",
        f"/v1/webhooks/{WEBHOOK_ID}/pause",
        None,
    ),
    "webhooks.resume": (
        lambda c: c.webhooks.resume(WEBHOOK_ID),
        "POST",
        f"/v1/webhooks/{WEBHOOK_ID}/resume",
        None,
    ),
    "webhooks.test": (
        lambda c: c.webhooks.test(WEBHOOK_ID),
        "POST",
        f"/v1/webhooks/{WEBHOOK_ID}/test",
        None,
    ),
    "webhooks.deliveries": (
        lambda c: c.webhooks.deliveries(
            WEBHOOK_ID,
            state="failed",
            event_type="deal.created",
            account_id=ACCOUNT_ID,
            limit=10,
            cursor="wdl_2",
        ),
        "GET",
        f"/v1/webhooks/{WEBHOOK_ID}/deliveries?state=failed&event_type=deal.created"
        f"&account_id={ACCOUNT_ID}&limit=10&cursor=wdl_2",
        None,
    ),
    "webhooks.delivery": (
        lambda c: c.webhooks.delivery(WEBHOOK_ID, DELIVERY_ID),
        "GET",
        f"/v1/webhooks/{WEBHOOK_ID}/deliveries/{DELIVERY_ID}",
        None,
    ),
    "webhooks.replay": (
        lambda c: c.webhooks.replay(WEBHOOK_ID, DELIVERY_ID),
        "POST",
        f"/v1/webhooks/{WEBHOOK_ID}/deliveries/{DELIVERY_ID}/replay",
        None,
    ),
}

ANSWERS: dict[str, tuple[int, Any]] = {
    "accounts.create": (202, ACCOUNT),
    "accounts.list": (200, {"accounts": [ACCOUNT], "next_cursor": None}),
    "accounts.get": (200, ACCOUNT),
    "accounts.update": (200, ACCOUNT),
    "accounts.update_credentials": (202, ACCOUNT),
    "accounts.start": (202, ACCOUNT),
    "accounts.stop": (202, ACCOUNT),
    "accounts.restart": (202, ACCOUNT),
    "accounts.delete": (200, ACCOUNT_DELETED),
    "brokers.servers": (200, SERVER_LIST),
    "brokers.check_server": (200, SERVER_CHECK),
    "capacity": (200, CAPACITY),
    "webhooks.list": (200, {"webhooks": [WEBHOOK]}),
    "webhooks.create": (201, WEBHOOK_SECRET),
    "webhooks.get": (200, WEBHOOK),
    "webhooks.update": (200, WEBHOOK),
    "webhooks.delete": (200, WEBHOOK_DELETED),
    "webhooks.rotate": (200, WEBHOOK_SECRET),
    "webhooks.pause": (200, WEBHOOK),
    "webhooks.resume": (200, WEBHOOK),
    "webhooks.test": (200, DELIVERY_DETAIL),
    "webhooks.deliveries": (200, {"deliveries": [DELIVERY], "next_cursor": None}),
    "webhooks.delivery": (200, DELIVERY_DETAIL),
    "webhooks.replay": (200, DELIVERY_DETAIL),
}

CHANGES = sorted(
    operation
    for operation, (_, method, _, _) in CALLS.items()
    if method != "GET" and operation not in ("accounts.create", "brokers.check_server")
)
READS = sorted(
    operation
    for operation, (_, method, _, _) in CALLS.items()
    if method == "GET" or operation == "brokers.check_server"
)


@pytest.mark.parametrize("flavour", ["sync", "async"])
@pytest.mark.parametrize("operation", sorted(CALLS))
def test_each_call_sends_its_operation_and_returns_the_answer(operation: str, flavour: str) -> None:
    call, method, path, body = CALLS[operation]
    status, answer = ANSWERS[operation]
    clients = scripted(respond(status, answer))

    outcome = run_partners(call, clients, flavour)

    assert outcome == answer, "the envelope comes back as the API sent it"
    (request,) = clients.transport.requests
    assert request.method == method
    assert str(request.url) == PARTNER_BASE_URL + path
    assert request.headers["Authorization"] == f"Bearer {PARTNER_KEY}"
    assert request.headers["Accept"] == "application/json"
    if operation == "accounts.create":
        assert request.headers["Idempotency-Key"] == KEY
    else:
        assert "Idempotency-Key" not in request.headers
    if body is None:
        assert request.content == b""
        assert "Content-Type" not in request.headers
    else:
        assert json.loads(request.content) == body
        assert request.headers["Content-Type"] == "application/json"


def test_ids_are_escaped_as_one_path_segment() -> None:
    clients = scripted(
        respond(200, ACCOUNT),
        respond(200, ACCOUNT),
        respond(200, WEBHOOK),
        respond(200, DELIVERY_DETAIL),
    )
    client = clients.partners()

    client.accounts.get("acc/../x?y")
    client.accounts.update("a b", {"label": "x"})
    client.webhooks.get("wh?x/../y")
    client.webhooks.delivery("wh 1", "wdl#1/..")

    first, second, third, fourth = clients.transport.requests
    assert first.url.raw_path.decode() == "/v1/accounts/acc%2F..%2Fx%3Fy"
    assert second.url.raw_path.decode() == "/v1/accounts/a%20b"
    assert third.url.raw_path.decode() == "/v1/webhooks/wh%3Fx%2F..%2Fy"
    assert fourth.url.raw_path.decode() == "/v1/webhooks/wh%201/deliveries/wdl%231%2F.."


def test_path_segments_that_are_empty_or_dots_are_refused() -> None:
    for call in (
        lambda c: c.accounts.get(""),
        lambda c: c.accounts.get("."),
        lambda c: c.accounts.get(".."),
        lambda c: c.accounts.update("..", {}),
        lambda c: c.accounts.delete(None),
        lambda c: c.accounts.start("."),
        lambda c: c.webhooks.get(""),
        lambda c: c.webhooks.get(".."),
        lambda c: c.webhooks.delete("."),
        lambda c: c.webhooks.delivery(WEBHOOK_ID, ".."),
        lambda c: c.webhooks.delivery("", DELIVERY_ID),
        lambda c: c.webhooks.replay(WEBHOOK_ID, ".."),
    ):
        clients = scripted()
        with pytest.raises(ValueError):
            call(clients.partners())
        assert clients.transport.requests == []


@pytest.mark.parametrize(
    "call",
    [
        lambda c: c.accounts.create(NEW_ACCOUNT, idempotency_key=""),
        lambda c: c.accounts.create(NEW_ACCOUNT, idempotency_key=" key"),
        lambda c: c.accounts.create(NEW_ACCOUNT, idempotency_key="key "),
        lambda c: c.accounts.create(NEW_ACCOUNT, idempotency_key=" key "),
        lambda c: c.accounts.create(NEW_ACCOUNT, idempotency_key="a" * 256),
        lambda c: c.accounts.create(NEW_ACCOUNT, idempotency_key="key\n"),
        lambda c: c.accounts.create(NEW_ACCOUNT, idempotency_key="key\t"),
        lambda c: c.accounts.create(NEW_ACCOUNT, idempotency_key="clé"),
        lambda c: c.accounts.create(NEW_ACCOUNT, idempotency_key=cast(Any, 12)),
        lambda c: c.brokers.servers(cast(Any, "ctrader")),
        lambda c: c.brokers.check_server(cast(Any, "mt5-ish"), "Broker-Live"),
        lambda c: c.brokers.servers("mt5", limit=True),
        lambda c: c.accounts.list(read_only="yes"),
        lambda c: c.accounts.update(ACCOUNT_ID, {"label": cast(Any, float("nan"))}),
        lambda c: c.accounts.list(max_retries=-1),
        lambda c: c.capacity(timeout=0),
        lambda c: c.webhooks.deliveries(WEBHOOK_ID, limit=True),
        lambda c: c.webhooks.rotate(WEBHOOK_ID, timeout=0),
    ],
)
def test_bad_arguments_are_refused_before_sending(call: Call) -> None:
    clients = scripted()

    with pytest.raises(ValueError):
        call(clients.partners())

    assert clients.transport.requests == []


@pytest.mark.parametrize("key", ["k", "k" * 255, "hk:connect key", "connect-usr_1 acct_2"])
def test_printable_account_create_keys_up_to_255_are_accepted(key: str) -> None:
    clients = scripted(respond(202, ACCOUNT))

    clients.partners().accounts.create(NEW_ACCOUNT, idempotency_key=key)

    (request,) = clients.transport.requests
    assert request.headers["Idempotency-Key"] == key


@pytest.mark.parametrize("key", [" key", "key ", " key "])
def test_account_create_key_with_a_space_at_either_end_is_refused(key: str) -> None:
    clients = scripted()

    with pytest.raises(ValueError, match="no space at either end"):
        clients.partners().accounts.create(NEW_ACCOUNT, idempotency_key=key)

    assert clients.transport.requests == []


def test_accounts_create_makes_a_key_when_none_is_given() -> None:
    clients = scripted(answer_lost(), respond(202, ACCOUNT))

    assert clients.partners().accounts.create(NEW_ACCOUNT) == ACCOUNT

    first, second = clients.transport.requests
    key = first.headers["Idempotency-Key"]
    assert second.headers["Idempotency-Key"] == key
    assert 1 <= len(key) <= 255
    assert all(" " <= char <= "~" for char in key)
    assert key != ""


@pytest.mark.parametrize("flavour", ["sync", "async"])
@pytest.mark.parametrize(
    "first",
    [
        answer_lost,
        lambda: respond(500, text="Internal Server Error"),
        lambda: respond(503, {"error": "environment_unavailable", "message": "Not taken."}),
        lambda: respond(503, {"error": "server_check_unavailable", "message": "Couldn't ask."}),
    ],
)
def test_accounts_create_retries_with_the_same_key(first: Callable[[], Any], flavour: str) -> None:
    clients = scripted(first(), respond(202, ACCOUNT))

    assert (
        run_partners(
            lambda c: c.accounts.create(NEW_ACCOUNT, idempotency_key=KEY), clients, flavour
        )
        == ACCOUNT
    )

    first_request, second_request = clients.transport.requests
    assert first_request.headers["Idempotency-Key"] == KEY
    assert second_request.headers["Idempotency-Key"] == KEY
    assert first_request.url == second_request.url
    assert first_request.content == second_request.content
    assert len(clients.clock.sleeps) == 1


@pytest.mark.parametrize("flavour", ["sync", "async"])
@pytest.mark.parametrize(
    "first",
    [
        answer_lost,
        lambda: respond(500, text="Internal Server Error"),
    ],
)
def test_accounts_create_that_may_have_been_received_ends_outcome_unknown(
    first: Callable[[], Any], flavour: str
) -> None:
    clients = scripted(first(), first(), first())

    with pytest.raises(OutcomeUnknown) as caught:
        run_partners(
            lambda c: c.accounts.create(NEW_ACCOUNT, idempotency_key=KEY),
            clients,
            flavour,
            max_retries=2,
        )

    assert caught.value.idempotency_key == KEY
    assert len(clients.transport.requests) == 3
    assert {request.headers["Idempotency-Key"] for request in clients.transport.requests} == {KEY}
    assert "trade" not in str(caught.value).lower()


@pytest.mark.parametrize("flavour", ["sync", "async"])
@pytest.mark.parametrize("code", ["environment_unavailable", "server_check_unavailable"])
def test_accounts_create_that_was_not_kept_raises_unavailable_with_the_key(
    code: str, flavour: str
) -> None:
    refusal = respond(503, {"error": code, "message": "Nothing was kept."})
    clients = scripted(refusal, refusal, refusal)

    with pytest.raises(Unavailable) as caught:
        run_partners(
            lambda c: c.accounts.create(NEW_ACCOUNT, idempotency_key=KEY),
            clients,
            flavour,
            max_retries=2,
        )

    assert caught.value.idempotency_key == KEY
    assert len(clients.transport.requests) == 3


def test_a_rate_limited_accounts_create_waits_for_retry_after() -> None:
    clients = scripted(
        respond(
            429,
            {"error": "rate_limited", "message": "Too many requests."},
            headers={"Retry-After": "2"},
        ),
        respond(202, ACCOUNT),
    )

    assert clients.partners().accounts.create(NEW_ACCOUNT, idempotency_key=KEY) == ACCOUNT
    assert clients.clock.sleeps == [2.0]
    assert {request.headers["Idempotency-Key"] for request in clients.transport.requests} == {KEY}


CREATE_REFUSALS = [
    (400, "idempotency_key_required", InvalidRequest),
    (401, "invalid_api_key", AuthenticationError),
    (402, "slots_exhausted", PaymentRequired),
    (402, "payment_required", PaymentRequired),
    (403, "organization_suspended", APIError),
    (409, "idempotency_conflict", Conflict),
    (409, "account_exists", Conflict),
    (409, "account_conflict", Conflict),
    (409, "external_account_id_taken", Conflict),
    (409, "no_active_environment", Conflict),
    (413, "payload_too_large", InvalidRequest),
    (422, "invalid_request", InvalidRequest),
    (422, "unknown_field", InvalidRequest),
    (422, "unsupported_platform", InvalidRequest),
    (422, "unsupported_credentials", InvalidRequest),
    (422, "server_not_found", InvalidRequest),
    (422, "account_rejected", InvalidRequest),
    (429, "login_throttled", RateLimited),
    (429, "replay_limit", RateLimited),
    (503, "environment_full", Unavailable),
]


@pytest.mark.parametrize("flavour", ["sync", "async"])
@pytest.mark.parametrize(("status", "code", "expected"), CREATE_REFUSALS)
def test_accounts_create_refusals_are_not_retried(
    status: int, code: str, expected: type[APIError], flavour: str
) -> None:
    body = {"error": code, "message": "Refused."}
    headers = {"Retry-After": "3"} if status == 429 else None
    clients = scripted(respond(status, body, headers=headers))

    with pytest.raises(APIError) as caught:
        run_partners(
            lambda c: c.accounts.create(NEW_ACCOUNT, idempotency_key=KEY),
            clients,
            flavour,
            max_retries=5,
        )

    assert type(caught.value) is expected
    assert (caught.value.status, caught.value.code, caught.value.body) == (status, code, body)
    assert caught.value.idempotency_key == KEY
    assert len(clients.transport.requests) == 1
    assert clients.clock.sleeps == []
    if status == 429:
        assert isinstance(caught.value, RateLimited)
        assert caught.value.retry_after == 3


@pytest.mark.parametrize("operation", CHANGES)
def test_a_change_is_sent_once_on_503(operation: str) -> None:
    call = CALLS[operation][0]
    clients = scripted(respond(503, {"error": "environment_unavailable", "message": "Not taken."}))

    with pytest.raises(Unavailable) as caught:
        call(clients.partners(max_retries=5))

    assert type(caught.value) is Unavailable
    assert len(clients.transport.requests) == 1
    assert clients.clock.sleeps == []


@pytest.mark.parametrize("flavour", ["sync", "async"])
@pytest.mark.parametrize(
    ("reply", "raised"),
    [
        (
            lambda: respond(503, {"error": "outcome_unknown", "message": "May still happen."}),
            Unavailable,
        ),
        (lambda: respond(500, text="Internal Server Error"), APIError),
        (answer_lost, APITimeoutError),
        (lambda: httpx.ReadError("reset after writing"), APIConnectionError),
        (connect_failed, APIConnectionError),
    ],
)
def test_a_change_is_sent_once_whatever_max_retries_says(
    reply: Callable[[], Any], raised: type[Exception], flavour: str
) -> None:
    clients = scripted(reply())

    with pytest.raises(raised) as caught:
        run_partners(
            lambda c: c.accounts.update(ACCOUNT_ID, {"label": "x"}),
            clients,
            flavour,
            max_retries=5,
        )

    assert type(caught.value) is raised
    assert len(clients.transport.requests) == 1
    assert clients.clock.sleeps == []


@pytest.mark.parametrize("flavour", ["sync", "async"])
@pytest.mark.parametrize("operation", READS)
def test_a_read_is_tried_again(operation: str, flavour: str) -> None:
    call = CALLS[operation][0]
    status, answer = ANSWERS[operation]
    clients = scripted(respond(500, text="Internal Server Error"), respond(status, answer))

    assert run_partners(call, clients, flavour) == answer

    first, second = clients.transport.requests
    assert second.url == first.url
    assert len(clients.clock.sleeps) == 1


def test_a_rate_limited_read_waits_and_retries() -> None:
    clients = scripted(
        respond(
            429,
            {"error": "rate_limited", "message": "Too many requests."},
            headers={"Retry-After": "4"},
        ),
        respond(200, CAPACITY),
    )

    assert clients.partners().capacity() == CAPACITY
    assert clients.clock.sleeps == [4.0]


def test_a_rate_limited_read_without_retry_after_raises_at_once() -> None:
    clients = scripted(respond(429, {"error": "rate_limited", "message": "Too many requests."}))

    with pytest.raises(RateLimited) as caught:
        clients.partners().capacity()

    assert caught.value.retry_after is None
    assert len(clients.transport.requests) == 1


@pytest.mark.parametrize(
    ("status", "code", "expected"),
    [
        (429, "login_throttled", RateLimited),
        (429, "replay_limit", RateLimited),
        (503, "environment_full", Unavailable),
    ],
)
def test_these_partner_refusals_are_never_retried_even_on_a_read(
    status: int, code: str, expected: type[APIError]
) -> None:
    body = {"error": code, "message": "Refused."}
    clients = scripted(respond(status, body, headers={"Retry-After": "5"}))

    with pytest.raises(APIError) as caught:
        clients.partners(max_retries=5).capacity()

    assert type(caught.value) is expected
    assert (caught.value.status, caught.value.code, caught.value.body) == (status, code, body)
    assert len(clients.transport.requests) == 1
    assert clients.clock.sleeps == []
    if expected is RateLimited:
        assert isinstance(caught.value, RateLimited)
        assert caught.value.retry_after == 5


ERRORS = [
    (401, "invalid_api_key", AuthenticationError),
    (403, "organization_suspended", APIError),
    (402, "slots_exhausted", PaymentRequired),
    (402, "payment_required", PaymentRequired),
    (404, "account_not_found", NotFound),
    (404, "webhook_not_found", NotFound),
    (404, "delivery_not_found", NotFound),
    (404, "not_found", NotFound),
    (409, "idempotency_conflict", Conflict),
    (409, "account_exists", Conflict),
    (409, "account_conflict", Conflict),
    (409, "external_account_id_taken", Conflict),
    (409, "no_active_environment", Conflict),
    (409, "account_deleting", Conflict),
    (409, "account_not_running", Conflict),
    (409, "account_busy", Conflict),
    (409, "credentials_required", Conflict),
    (409, "endpoint_limit", Conflict),
    (409, "endpoint_paused", Conflict),
    (409, "not_replayable", Conflict),
    (400, "idempotency_key_required", InvalidRequest),
    (413, "payload_too_large", InvalidRequest),
    (422, "invalid_request", InvalidRequest),
    (422, "unknown_field", InvalidRequest),
    (422, "unsupported_platform", InvalidRequest),
    (422, "unsupported_credentials", InvalidRequest),
    (422, "server_not_found", InvalidRequest),
    (422, "account_rejected", InvalidRequest),
    (429, "rate_limited", RateLimited),
    (429, "login_throttled", RateLimited),
    (429, "replay_limit", RateLimited),
    (503, "environment_full", Unavailable),
    (503, "environment_unavailable", Unavailable),
    (503, "server_check_unavailable", Unavailable),
    (503, "outcome_unknown", Unavailable),
    (500, "internal_error", APIError),
    (405, "method_not_allowed", APIError),
]


@pytest.mark.parametrize("flavour", ["sync", "async"])
@pytest.mark.parametrize(("status", "code", "expected"), ERRORS)
def test_each_error_code_maps_to_its_exception(
    status: int, code: str, expected: type[APIError], flavour: str
) -> None:
    body = {"error": code, "message": "Refused."}
    for call in (
        lambda c: c.accounts.get(ACCOUNT_ID),
        lambda c: c.accounts.delete(ACCOUNT_ID),
    ):
        clients = scripted(respond(status, body, headers={"Retry-After": "3"}))

        with pytest.raises(APIError) as caught:
            run_partners(call, clients, flavour, max_retries=0)

        assert type(caught.value) is expected
        assert (caught.value.status, caught.value.code, caught.value.body) == (status, code, body)
        assert caught.value.idempotency_key is None
        if expected is RateLimited:
            assert isinstance(caught.value, RateLimited)
            assert caught.value.retry_after == 3


def test_patch_sends_null_for_a_field_being_cleared_and_leaves_out_others() -> None:
    clients = scripted(
        respond(200, ACCOUNT),
        respond(200, ACCOUNT),
        respond(200, ACCOUNT),
        respond(200, ACCOUNT),
        respond(200, WEBHOOK),
    )
    client = clients.partners()

    client.accounts.update(ACCOUNT_ID, {"label": None})
    client.accounts.update(
        ACCOUNT_ID, {"external_account_id": None, "external_user_id": "usr_9481b"}
    )
    client.accounts.update(ACCOUNT_ID, {"label": "Calls"})
    client.accounts.update(ACCOUNT_ID, {})
    client.webhooks.update(WEBHOOK_ID, {"name": "Calls"})

    first, second, third, fourth, fifth = clients.transport.requests
    assert json.loads(first.content) == {"label": None}
    assert json.loads(second.content) == {
        "external_account_id": None,
        "external_user_id": "usr_9481b",
    }
    assert "label" not in json.loads(second.content)
    assert json.loads(third.content) == {"label": "Calls"}
    assert json.loads(fourth.content) == {}
    assert json.loads(fifth.content) == {"name": "Calls"}
    for request in (first, second, third, fourth, fifth):
        assert request.headers["Content-Type"] == "application/json"


def test_partner_key_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BROKERSOCKET_PARTNER_KEY", PARTNER_KEY)
    monkeypatch.delenv("BROKERSOCKET_API_KEY", raising=False)
    clients = scripted(respond(200, CAPACITY))
    http = httpx.Client(transport=FakeTransport(clients.transport.handle))

    BrokersocketPartners(http_client=http).capacity()

    (request,) = clients.transport.requests
    assert request.headers["Authorization"] == f"Bearer {PARTNER_KEY}"
    assert str(request.url) == f"{PARTNER_BASE_URL}/v1/capacity"


def test_no_partner_key_is_refused_and_the_workspace_key_is_never_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("BROKERSOCKET_PARTNER_KEY", raising=False)
    monkeypatch.setenv("BROKERSOCKET_API_KEY", API_KEY)

    for factory in (BrokersocketPartners, AsyncBrokersocketPartners):
        with pytest.raises(BrokersocketError, match="BROKERSOCKET_PARTNER_KEY"):
            factory()


def test_partner_base_url_option() -> None:
    clients = scripted(respond(200, CAPACITY))

    clients.partners(base_url="http://localhost:8080/").capacity()

    (request,) = clients.transport.requests
    assert str(request.url) == "http://localhost:8080/v1/capacity"


def test_the_partner_key_and_password_stay_out_of_reprs_and_errors() -> None:
    clients = scripted(respond(401, {"error": "invalid_api_key", "message": "Not a current key."}))
    client = clients.partners(max_retries=0)

    with pytest.raises(AuthenticationError) as caught:
        client.accounts.create(NEW_ACCOUNT)

    password = NEW_ACCOUNT["credentials"]["password"]
    for text in (repr(client), str(caught.value), repr(caught.value)):
        assert PARTNER_KEY not in text
        assert password not in text


@pytest.mark.parametrize("flavour", ["sync", "async"])
@pytest.mark.parametrize(
    "call",
    [
        lambda c: c.accounts.create(NEW_ACCOUNT, idempotency_key=KEY),
        lambda c: c.accounts.update(ACCOUNT_ID, {"label": "x"}),
        lambda c: c.brokers.check_server("mt4", "Broker-Live"),
        lambda c: c.webhooks.deliveries(WEBHOOK_ID),
        lambda c: c.capacity(),
    ],
)
def test_default_attempt_timeout_is_forty_seconds(call: Call, flavour: str) -> None:
    clients = scripted(respond(200, {}))

    run_partners(call, clients, flavour)

    (request,) = clients.transport.requests
    assert request.extensions["timeout"] == httpx.Timeout(40).as_dict()


@pytest.mark.parametrize("platform", ["mt5", "mt4"])
def test_broker_paths_cover_mt5_and_mt4(platform: PartnerPlatform) -> None:
    clients = scripted(respond(200, SERVER_LIST), respond(200, SERVER_CHECK))

    client = clients.partners()
    client.brokers.servers(platform)
    client.brokers.check_server(platform, "Broker-Live")

    first, second = clients.transport.requests
    assert first.url.path == f"/v1/brokers/{platform}/servers"
    assert second.url.path == f"/v1/brokers/{platform}/servers/check"


def test_partner_types_exported_from_types() -> None:
    assert EVENT["account"] is not None
    assert EVENT["account"]["platform"] == "mt4"
    assert EVENT_TYPE == "request.settled"
    assert PLATFORM == "mt4"
    assert STATUS == "connected"
