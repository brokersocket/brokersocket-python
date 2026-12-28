"""The Trade copier, webhook, rules, journal and hosted EA calls: what each sends, what it returns,
how its refusals raise, and that a change is sent once however many retries the client allows."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from brokersocket import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AuthenticationError,
    Conflict,
    InvalidRequest,
    NotFound,
    PaymentRequired,
    RateLimited,
    ReadOnlyAccount,
    RuleBlocked,
    Unavailable,
)
from brokersocket._generated.operations import OPERATIONS
from brokersocket.types import (
    ApplyRulePreset,
    AttachHostedEa,
    CloneRules,
    CreateCopier,
    CreateRule,
    NewWebhook,
    PreviewRule,
    RuleDefinitionPositionParam,
    UpdateJournalTrade,
)

from .fakes import (
    ACCOUNT,
    BASE_URL,
    Call,
    CutShort,
    answer_lost,
    connect_failed,
    respond,
    run,
    scripted,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "spec"

CP = "cp_01kc3m9qf2v8s5t6x4b0c1d2e7"
CF = "cf_01kc3m9qf3a1b2c3d4e5f6g7h8"
TRACE = "acc_1-42-cf_y"
WH = "wh_01jabc0000000000000000000a"
DL = "wdl_01jxyz000000000000000000b"
RA = "acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f"
RL = "rl_01kc3m9qf2v8s5t6x4b0c1d2e7"
EV = "ev_01kc3m9qf2v8s5t6x4b0c1d2e7"
PACK = "two_step_challenge"
JT = "jt_01kc3m9qp1a2b3c4d5e6f7a8b9"
EA = "3f1c2d3e-4a5b-4c6d-8e7f-0a1b2c3d4e5f"
CHART = "7d8e9f0a-1b2c-4d3e-9f4a-5b6c7d8e9f0a"
UPLOAD = "0195f1e2-a3b4-7c8d-9e0f-1a2b3c4d5e6f"
SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

NEW_COPIER: CreateCopier = {
    "name": "Prop 100k to 200k",
    "master_account": "acc_master",
    "followers": [
        {
            "account": "acc_follower",
            "settings": {"sizing": {"mode": "balance_ratio", "value": 1.0}, "max_lots": None},
        }
    ],
}
NEW_WEBHOOK: NewWebhook = {
    "name": "Fills",
    "url": "https://example.com/hooks",
    "events": ["deal.created"],
}
RULE_DEFINITION: RuleDefinitionPositionParam = {
    "version": 1,
    "scope": {"type": "position"},
    "stages": [{"when": {"type": "opened"}, "then": [{"type": "close"}]}],
}
RULE_CREATE: CreateRule = {
    "account": RA,
    "name": "Close opened",
    "template": "custom",
    "definition": RULE_DEFINITION,
    "enabled": True,
    "monitor_only": False,
}
RULE_PREVIEW: PreviewRule = {
    "account": RA,
    "template": "custom",
    "definition": RULE_DEFINITION,
}
APPLY_RULE_PRESET: ApplyRulePreset = {
    "accounts": [RA],
    "inputs": {"start_balance": 100000},
    "monitor_only": False,
}
CLONE_RULES: CloneRules = {
    "rules": [RL],
    "accounts": [RA],
    "monitor_only": True,
}
REVIEW: UpdateJournalTrade = {"grade": "A", "playbook": None, "notes": {"takeaway": "Waited."}}
PROGRAM = {"name": "Grid.ex5", "size": 4096, "sha256": SHA256}
ATTACH_EA: AttachHostedEa = {
    "upload": UPLOAD,
    "file": {"name": "Grid.ex5", "size": 4096, "sha256": SHA256},
    "charts": [{"symbol": "EURUSD", "timeframe": "H1", "allow_trading": False}],
}
JOURNAL_FILTERS = {
    "account": RA,
    "currency": "USD",
    "symbol": "EURUSD",
    "side": "long",
    "outcome": "win",
    "playbook": "none",
    "tag": "tg_1",
    "source": "copier:unnamed",
    "review": "unreviewed",
    "from_": "2026-12-01",
    "to": "2026-12-24",
    "tz": "Europe/London",
    "q": "late entry",
}
JOURNAL_QUERY = (
    f"account={RA}&currency=USD&symbol=EURUSD&side=long&outcome=win&playbook=none&tag=tg_1"
    "&source=copier%3Aunnamed&review=unreviewed&from=2026-12-01&to=2026-12-24"
    "&tz=Europe%2FLondon&q=late+entry"
)

# Each copier, webhook, rules, journal and hosted EA operation: the call, the path and query it
# must send, and the exact body (None: no body at all). A new operation in the document fails
# test_every_control_operation_is_covered until it's added here.
CONTROL_CALLS: dict[str, tuple[Call, str, Any]] = {
    "list_copiers": (lambda c: c.copiers.list(), "/v1/copiers", None),
    "create_copier": (lambda c: c.copiers.create(NEW_COPIER), "/v1/copiers", NEW_COPIER),
    "preview_copier": (
        lambda c: c.copiers.preview(
            master="acc_m", follower="acc_f", mode="multiplier", value=1.5, max_lots="off"
        ),
        "/v1/copiers/preview?master=acc_m&follower=acc_f&mode=multiplier&value=1.5&max_lots=off",
        None,
    ),
    "copier": (lambda c: c.copiers.get(CP), f"/v1/copiers/{CP}", None),
    "update_copier": (
        lambda c: c.copiers.update(CP, {"status": "paused"}),
        f"/v1/copiers/{CP}",
        {"status": "paused"},
    ),
    "delete_copier": (lambda c: c.copiers.delete(CP), f"/v1/copiers/{CP}", None),
    "engage_copier_kill_switch": (
        lambda c: c.copiers.engage_kill_switch(CP),
        f"/v1/copiers/{CP}/kill-switch",
        None,
    ),
    "lift_copier_kill_switch": (
        lambda c: c.copiers.lift_kill_switch(CP),
        f"/v1/copiers/{CP}/kill-switch",
        None,
    ),
    "add_follower": (
        lambda c: c.copiers.add_follower(CP, {"account": "acc_f"}),
        f"/v1/copiers/{CP}/followers",
        {"account": "acc_f"},
    ),
    "change_follower": (
        lambda c: c.copiers.change_follower(
            CP, CF, {"settings": {"sl_buffer": None}, "resume": True}
        ),
        f"/v1/copiers/{CP}/followers/{CF}",
        {"settings": {"sl_buffer": None}, "resume": True},
    ),
    "remove_follower": (
        lambda c: c.copiers.remove_follower(CP, CF),
        f"/v1/copiers/{CP}/followers/{CF}",
        None,
    ),
    "follower_symbols": (
        lambda c: c.copiers.follower_symbols(CP, CF),
        f"/v1/copiers/{CP}/followers/{CF}/symbols",
        None,
    ),
    "put_follower_symbols": (
        lambda c: c.copiers.put_follower_symbols(
            CP, CF, {"mappings": [{"master": "XAUUSD", "follower": None, "confirmed": False}]}
        ),
        f"/v1/copiers/{CP}/followers/{CF}/symbols",
        {"mappings": [{"master": "XAUUSD", "follower": None, "confirmed": False}]},
    ),
    "rescan_follower_symbols": (
        lambda c: c.copiers.rescan_follower_symbols(CP, CF),
        f"/v1/copiers/{CP}/followers/{CF}/symbols/rescan",
        None,
    ),
    "copier_status": (lambda c: c.copiers.status(CP), f"/v1/copiers/{CP}/status", None),
    "copy_traces": (
        lambda c: c.copiers.traces(CP, follower=CF, result="skipped", cursor="t_9", limit=20),
        f"/v1/copiers/{CP}/traces?follower={CF}&result=skipped&cursor=t_9&limit=20",
        None,
    ),
    "copy_trace": (lambda c: c.copiers.trace(CP, TRACE), f"/v1/copiers/{CP}/traces/{TRACE}", None),
    "copier_scorecard": (
        lambda c: c.copiers.scorecard(CP, days=7),
        f"/v1/copiers/{CP}/scorecard?days=7",
        None,
    ),
    "list_webhooks": (lambda c: c.webhooks.list(), "/v1/webhooks", None),
    "create_webhook": (lambda c: c.webhooks.create(NEW_WEBHOOK), "/v1/webhooks", NEW_WEBHOOK),
    "webhook": (lambda c: c.webhooks.get(WH), f"/v1/webhooks/{WH}", None),
    "update_webhook": (
        lambda c: c.webhooks.update(WH, {"accounts": None}),
        f"/v1/webhooks/{WH}",
        {"accounts": None},
    ),
    "delete_webhook": (lambda c: c.webhooks.delete(WH), f"/v1/webhooks/{WH}", None),
    "rotate_webhook_secret": (
        lambda c: c.webhooks.rotate_secret(WH),
        f"/v1/webhooks/{WH}/rotate",
        None,
    ),
    "pause_webhook": (lambda c: c.webhooks.pause(WH), f"/v1/webhooks/{WH}/pause", None),
    "resume_webhook": (lambda c: c.webhooks.resume(WH), f"/v1/webhooks/{WH}/resume", None),
    "test_webhook": (
        lambda c: c.webhooks.test(WH, {"resume": True}),
        f"/v1/webhooks/{WH}/test",
        {"resume": True},
    ),
    "webhook_deliveries": (
        lambda c: c.webhooks.deliveries(WH, event="deal.created", status="failed", before=DL),
        f"/v1/webhooks/{WH}/deliveries?event=deal.created&status=failed&before={DL}",
        None,
    ),
    "webhook_delivery": (
        lambda c: c.webhooks.delivery(WH, DL),
        f"/v1/webhooks/{WH}/deliveries/{DL}",
        None,
    ),
    "replay_webhook_delivery": (
        lambda c: c.webhooks.replay_delivery(WH, DL),
        f"/v1/webhooks/{WH}/deliveries/{DL}/replay",
        None,
    ),
    "retry_webhook_delivery": (
        lambda c: c.webhooks.retry_delivery(WH, DL),
        f"/v1/webhooks/{WH}/deliveries/{DL}/retry",
        None,
    ),
    "list_rules": (
        lambda c: c.rules.list(account=RA, scope="position", status="active"),
        f"/v1/rules?account={RA}&scope=position&status=active",
        None,
    ),
    "create_rule": (lambda c: c.rules.create(RULE_CREATE), "/v1/rules", RULE_CREATE),
    "preview_rule": (lambda c: c.rules.preview(RULE_PREVIEW), "/v1/rules/preview", RULE_PREVIEW),
    "rule_status": (
        lambda c: c.rules.status(account=RA),
        f"/v1/rules/status?account={RA}",
        None,
    ),
    "rule": (lambda c: c.rules.get(RL), f"/v1/rules/{RL}", None),
    "update_rule": (
        lambda c: c.rules.update(RL, {"name": "Early breakeven"}),
        f"/v1/rules/{RL}",
        {"name": "Early breakeven"},
    ),
    "delete_rule": (lambda c: c.rules.delete(RL), f"/v1/rules/{RL}", None),
    "lift_rule_lock": (
        lambda c: c.rules.lift_lock(RL, {"confirm": True}),
        f"/v1/rules/{RL}/lift",
        {"confirm": True},
    ),
    "list_rule_presets": (lambda c: c.rules.presets(), "/v1/rules/presets", None),
    "apply_rule_preset": (
        lambda c: c.rules.apply_preset(PACK, APPLY_RULE_PRESET),
        f"/v1/rules/presets/{PACK}/apply",
        APPLY_RULE_PRESET,
    ),
    "clone_rules": (lambda c: c.rules.clone(CLONE_RULES), "/v1/rules/clone", CLONE_RULES),
    "list_rule_executions": (
        lambda c: c.rules.executions(
            account=RA,
            rule=RL,
            outcome="applied",
            since="1798036277204",
            cursor="next-page",
            limit=50,
        ),
        f"/v1/rules/executions?account={RA}&rule={RL}&outcome=applied"
        "&since=1798036277204&cursor=next-page&limit=50",
        None,
    ),
    "rule_execution": (
        lambda c: c.rules.execution(EV),
        f"/v1/rules/executions/{EV}",
        None,
    ),
    "list_journal_trades": (
        lambda c: c.journal.trades(**JOURNAL_FILTERS, page=2, per_page=50),
        f"/v1/journal/trades?{JOURNAL_QUERY}&page=2&per_page=50",
        None,
    ),
    "journal_trade": (lambda c: c.journal.trade(JT), f"/v1/journal/trades/{JT}", None),
    "update_journal_trade": (
        lambda c: c.journal.update_trade(JT, REVIEW),
        f"/v1/journal/trades/{JT}",
        REVIEW,
    ),
    "journal_stats": (
        lambda c: c.journal.stats(**JOURNAL_FILTERS),
        f"/v1/journal/stats?{JOURNAL_QUERY}",
        None,
    ),
    "list_journal_playbooks": (lambda c: c.journal.playbooks(), "/v1/journal/playbooks", None),
    "list_journal_tags": (lambda c: c.journal.tags(), "/v1/journal/tags", None),
    "journal_day": (
        lambda c: c.journal.day("2026-12-24", account=RA, tz="UTC"),
        f"/v1/journal/days/2026-12-24?account={RA}&tz=UTC",
        None,
    ),
    "update_journal_day": (
        lambda c: c.journal.update_day("2026-12-24", {"debrief": "Quiet."}, account=RA, tz="UTC"),
        f"/v1/journal/days/2026-12-24?account={RA}&tz=UTC",
        {"debrief": "Quiet."},
    ),
    "list_hosted_eas": (lambda c: c.hosted_eas.list(), "/v1/ea/accounts", None),
    "get_hosted_ea": (lambda c: c.hosted_eas.get(RA), f"/v1/ea/accounts/{RA}", None),
    "get_hosted_ea_logs": (
        lambda c: c.hosted_eas.logs(
            RA,
            "experts",
            since_ms=1790000000000,
            current_run=True,
            chart=CHART,
            problems_only=False,
            limit=300,
        ),
        f"/v1/ea/accounts/{RA}/logs/experts?since_ms=1790000000000&current_run=true"
        f"&chart={CHART}&problems_only=false&limit=300",
        None,
    ),
    "create_ea_compile_url": (
        lambda c: c.hosted_eas.create_compile_url({"platform": "mt5", "entry_file": None}),
        "/v1/ea/compile-url",
        {"platform": "mt5", "entry_file": None},
    ),
    "create_ea_upload_url": (
        lambda c: c.hosted_eas.create_upload_url(RA, {"files": [{**PROGRAM, "kind": "expert"}]}),
        f"/v1/ea/accounts/{RA}/uploads",
        {"files": [{**PROGRAM, "kind": "expert"}]},
    ),
    "attach_hosted_ea": (
        lambda c: c.hosted_eas.attach(RA, ATTACH_EA),
        f"/v1/ea/accounts/{RA}/files",
        ATTACH_EA,
    ),
    "replace_hosted_ea": (
        lambda c: c.hosted_eas.replace(RA, EA, {"upload": UPLOAD, "file": PROGRAM, "urls": []}),
        f"/v1/ea/accounts/{RA}/files/{EA}/replace",
        {"upload": UPLOAD, "file": PROGRAM, "urls": []},
    ),
    "rollback_hosted_ea": (
        lambda c: c.hosted_eas.rollback(RA, EA, {}),
        f"/v1/ea/accounts/{RA}/files/{EA}/rollback",
        {},
    ),
    "update_hosted_ea_urls": (
        lambda c: c.hosted_eas.update_urls(RA, EA, {"urls": ["https://example.com"]}),
        f"/v1/ea/accounts/{RA}/files/{EA}/urls",
        {"urls": ["https://example.com"]},
    ),
    "delete_hosted_ea": (
        lambda c: c.hosted_eas.delete(RA, EA),
        f"/v1/ea/accounts/{RA}/files/{EA}",
        None,
    ),
    "attach_hosted_ea_chart": (
        lambda c: c.hosted_eas.attach_chart(RA, EA, {"symbol": "XAUUSD", "timeframe": "M15"}),
        f"/v1/ea/accounts/{RA}/files/{EA}/charts",
        {"symbol": "XAUUSD", "timeframe": "M15"},
    ),
    "update_hosted_ea_chart": (
        lambda c: c.hosted_eas.update_chart(RA, CHART, {"preset": None, "paused": True}),
        f"/v1/ea/accounts/{RA}/charts/{CHART}",
        {"preset": None, "paused": True},
    ),
    "delete_hosted_ea_chart": (
        lambda c: c.hosted_eas.delete_chart(RA, CHART),
        f"/v1/ea/accounts/{RA}/charts/{CHART}",
        None,
    ),
    "update_hosted_ea_auto_trading": (
        lambda c: c.hosted_eas.update_auto_trading(RA, {"enabled": False}),
        f"/v1/ea/accounts/{RA}/autotrading",
        {"enabled": False},
    ),
    "control_hosted_ea": (
        lambda c: c.hosted_eas.control(RA, {"action": "restart"}),
        f"/v1/ea/accounts/{RA}/actions",
        {"action": "restart"},
    ),
    "list_hosted_ea_data_files": (
        lambda c: c.hosted_eas.data_files(RA),
        f"/v1/ea/accounts/{RA}/data-files",
        None,
    ),
    "commit_hosted_ea_data_file": (
        lambda c: c.hosted_eas.commit_data_file(
            RA, {"upload": UPLOAD, "file": {**PROGRAM, "path": "state/levels.csv"}}
        ),
        f"/v1/ea/accounts/{RA}/data-files",
        {"upload": UPLOAD, "file": {**PROGRAM, "path": "state/levels.csv"}},
    ),
    "read_hosted_ea_data_file": (
        lambda c: c.hosted_eas.read_data_file(RA, "state/my levels&1.csv"),
        f"/v1/ea/accounts/{RA}/data-files/content?path=state%2Fmy+levels%261.csv",
        None,
    ),
    "delete_hosted_ea_data_file": (
        lambda c: c.hosted_eas.delete_data_file(RA, "state/levels.csv"),
        f"/v1/ea/accounts/{RA}/data-files/content?path=state%2Flevels.csv",
        None,
    ),
}

CONTROL_OPERATIONS = {op.id: op for op in OPERATIONS if not op.template.startswith("/v1/accounts")}
# preview_rule is a POST that stores nothing, so it is a read for retries.
CONTROL_READ_IDS = {"preview_rule"}
CHANGES = sorted(
    op.id
    for op in CONTROL_OPERATIONS.values()
    if op.method != "GET" and op.id not in CONTROL_READ_IDS
)
READS = sorted(
    op.id for op in CONTROL_OPERATIONS.values() if op.method == "GET" or op.id in CONTROL_READ_IDS
)


def documented_answers(operation: str) -> list[tuple[int, Any]]:
    """The operation's documented successful answers, as the API sends them."""
    if operation == "read_hosted_ea_data_file":
        # The one answer that isn't JSON: a file's bytes.
        return [(200, b"symbol,price\nEURUSD,1.10\n")]
    examples = json.loads((FIXTURES / f"{operation}.json").read_text())
    return [
        (int(status), body)
        for status, named in sorted(examples.items())
        for body in named.values()
        if 200 <= int(status) < 300
    ]


def documented_answer(operation: str) -> Any:
    """The operation's first documented successful answer, as the API sends it."""
    return documented_answers(operation)[0][1]


def reply(status: int, answer: Any) -> httpx.Response:
    if isinstance(answer, bytes):
        return httpx.Response(status, content=answer)
    return respond(status, answer)


def answer_cases() -> list[Any]:
    return [
        pytest.param(operation, status, answer, id=f"{operation}-{status}-{index}")
        for operation in sorted(CONTROL_CALLS)
        for index, (status, answer) in enumerate(documented_answers(operation))
    ]


def test_every_control_operation_is_covered() -> None:
    assert set(CONTROL_CALLS) == set(CONTROL_OPERATIONS)


@pytest.mark.parametrize("flavour", ["sync", "async"])
@pytest.mark.parametrize(("operation", "status", "answer"), answer_cases())
def test_each_call_sends_its_operation_and_returns_the_answer(
    operation: str, status: int, answer: Any, flavour: str
) -> None:
    call, path, body = CONTROL_CALLS[operation]
    clients = scripted(reply(status, answer))

    outcome = run(call, clients, flavour)

    assert outcome == answer, "the envelope comes back as the API sent it"
    (request,) = clients.transport.requests
    assert request.method == CONTROL_OPERATIONS[operation].method
    assert str(request.url) == BASE_URL + path
    assert "Idempotency-Key" not in request.headers
    if body is None:
        assert request.content == b""
        assert "Content-Type" not in request.headers
    else:
        assert json.loads(request.content) == body
        assert request.headers["Content-Type"] == "application/json"


def test_a_webhook_test_with_no_options_sends_no_body() -> None:
    clients = scripted(respond(200, documented_answer("test_webhook")))

    clients.sync().webhooks.test(WH)

    (request,) = clients.transport.requests
    assert request.content == b""


def test_ids_are_escaped_as_one_path_segment() -> None:
    clients = scripted(respond(200, {}), respond(200, {}))
    client = clients.sync()

    client.copiers.trace("cp/../x", "..a b")
    client.webhooks.delivery("wh?x", "#1")

    first, second = clients.transport.requests
    assert first.url.raw_path.decode() == "/v1/copiers/cp%2F..%2Fx/traces/..a%20b"
    assert second.url.raw_path.decode() == "/v1/webhooks/wh%3Fx/deliveries/%231"


# The exception each documented code raises, on a read and on a change. The exception is the
# same for both: what differs is that a change is never sent again (see below).
REFUSALS = [
    (401, "missing_api_key", AuthenticationError, AuthenticationError),
    (401, "invalid_api_key", AuthenticationError, AuthenticationError),
    (404, "not_found", NotFound, NotFound),
    (400, "invalid_request", InvalidRequest, InvalidRequest),
    (422, "invalid_request", InvalidRequest, InvalidRequest),
    (422, "invalid", InvalidRequest, InvalidRequest),
    (413, "payload_too_large", InvalidRequest, InvalidRequest),
    (429, "rate_limited", RateLimited, RateLimited),
    (503, "not_ready", Unavailable, Unavailable),
    (503, "control_unavailable", Unavailable, Unavailable),
    (503, "host_unavailable", Unavailable, Unavailable),
    (409, "conflict", Conflict, Conflict),
    (409, "too_many_webhooks", Conflict, Conflict),
    (409, "endpoint_paused", Conflict, Conflict),
    (409, "not_retrying", Conflict, Conflict),
    (409, "not_replayable", Conflict, Conflict),
    (403, "forbidden", APIError, APIError),
    (402, "payment_required", PaymentRequired, PaymentRequired),
    (503, "compiler_unavailable", Unavailable, Unavailable),
]


@pytest.mark.parametrize("flavour", ["sync", "async"])
@pytest.mark.parametrize(("status", "code", "on_read", "on_change"), REFUSALS)
def test_refusals_raise_their_exception(
    status: int, code: str, on_read: type[APIError], on_change: type[APIError], flavour: str
) -> None:
    body = {"error": code, "message": "Refused.", "errors": {}}
    for call, expected in (
        (lambda c: c.copiers.get(CP), on_read),
        (lambda c: c.copiers.update(CP, {"name": "x"}), on_change),
        (lambda c: c.rules.get(RL), on_read),
        (lambda c: c.rules.update(RL, {"name": "x"}), on_change),
        (lambda c: c.hosted_eas.read_data_file(RA, "levels.csv"), on_read),
        (lambda c: c.hosted_eas.attach(RA, ATTACH_EA), on_change),
    ):
        clients = scripted(respond(status, body))

        with pytest.raises(APIError) as caught:
            run(call, clients, flavour, max_retries=0)

        assert type(caught.value) is expected
        assert (caught.value.status, caught.value.code, caught.value.body) == (status, code, body)
        assert caught.value.idempotency_key is None


def test_an_invalid_copier_body_names_each_field() -> None:
    body = {
        "error": "invalid",
        "message": "The value must be above 0.",
        "errors": {"followers.0.settings.sizing.value": ["The value must be above 0."]},
    }
    clients = scripted(respond(422, body))

    with pytest.raises(InvalidRequest) as caught:
        clients.sync().copiers.create(NEW_COPIER)

    assert caught.value.body["errors"] == body["errors"]


def test_an_invalid_rule_body_names_each_field() -> None:
    body = {
        "error": "invalid",
        "message": "The value must be above 0.",
        "errors": {"stages.0.when.value": ["The value must be above 0."]},
    }
    clients = scripted(respond(422, body))

    with pytest.raises(InvalidRequest) as caught:
        clients.sync().rules.create(RULE_CREATE)

    assert caught.value.body["errors"] == body["errors"]


UNAVAILABLE = {"error": "control_unavailable", "message": "Couldn't reach it."}
LIMITED = {"error": "rate_limited", "message": "Too many requests."}


@pytest.mark.parametrize(
    ("reply", "raised"),
    [
        (lambda: respond(503, UNAVAILABLE), Unavailable),
        (lambda: respond(503, {"error": "not_ready", "message": "Starting."}), Unavailable),
        (lambda: respond(429, LIMITED, headers={"Retry-After": "1"}), RateLimited),
        (lambda: respond(502, text="<html>Bad gateway</html>"), APIError),
        (answer_lost, APITimeoutError),
        (lambda: httpx.ReadError("reset after writing"), APIConnectionError),
        (connect_failed, APIConnectionError),
        (lambda: httpx.Response(200, stream=CutShort()), APIConnectionError),
    ],
)
@pytest.mark.parametrize("operation", CHANGES)
def test_a_change_is_sent_once_whatever_max_retries_says(
    operation: str, reply: Callable[[], Any], raised: type[Exception]
) -> None:
    call = CONTROL_CALLS[operation][0]
    clients = scripted(reply())

    with pytest.raises(raised) as caught:
        call(clients.sync(max_retries=5))

    assert type(caught.value) is raised
    assert len(clients.transport.requests) == 1
    assert clients.clock.sleeps == []


@pytest.mark.parametrize(
    "operation", ["replay_webhook_delivery", "update_journal_day", "control_hosted_ea"]
)
def test_a_change_is_sent_once_async(operation: str) -> None:
    clients = scripted(answer_lost())

    with pytest.raises(APITimeoutError):
        run(CONTROL_CALLS[operation][0], clients, "async", max_retries=5)

    assert len(clients.transport.requests) == 1


@pytest.mark.parametrize("flavour", ["sync", "async"])
@pytest.mark.parametrize(
    "first",
    [
        lambda: respond(503, UNAVAILABLE),
        lambda: respond(503, {"error": "not_ready", "message": "Starting."}),
        lambda: respond(500, text="Internal Server Error"),
        answer_lost,
        lambda: httpx.Response(200, stream=CutShort()),
    ],
)
@pytest.mark.parametrize("operation", READS)
def test_a_read_is_tried_again(operation: str, first: Callable[[], Any], flavour: str) -> None:
    call = CONTROL_CALLS[operation][0]
    answer = documented_answer(operation)
    clients = scripted(first(), reply(200, answer))

    assert run(call, clients, flavour) == answer
    first_request, second_request = clients.transport.requests
    assert second_request.url == first_request.url


def test_a_rate_limited_read_waits_for_retry_after() -> None:
    answer = documented_answer("list_webhooks")
    clients = scripted(respond(429, LIMITED, headers={"Retry-After": "4"}), respond(200, answer))

    assert clients.sync().webhooks.list() == answer
    assert clients.clock.sleeps == [4.0]


def test_a_rate_limited_read_without_retry_after_raises_at_once() -> None:
    clients = scripted(respond(429, LIMITED))

    with pytest.raises(RateLimited) as caught:
        clients.sync().copiers.list()

    assert caught.value.retry_after is None
    assert len(clients.transport.requests) == 1


def test_a_rate_limited_change_carries_retry_after_and_is_not_repeated() -> None:
    clients = scripted(respond(429, LIMITED, headers={"Retry-After": "2"}))

    with pytest.raises(RateLimited) as caught:
        clients.sync(max_retries=3).copiers.engage_kill_switch(CP)

    assert caught.value.retry_after == 2
    assert len(clients.transport.requests) == 1


@pytest.mark.parametrize(
    "call",
    [
        lambda c: c.copiers.get(""),
        lambda c: c.copiers.change_follower(CP, "", {}),
        lambda c: c.copiers.trace(CP, ""),
        lambda c: c.webhooks.delivery(WH, ""),
        lambda c: c.webhooks.delete(None),
        lambda c: c.copiers.traces(CP, limit=True),
        lambda c: c.copiers.preview(master="a", follower="b", mode="fixed", value=float("nan")),
        lambda c: c.copiers.update(CP, {"name": float("inf")}),
        lambda c: c.copiers.list(max_retries=-1),
        lambda c: c.webhooks.pause(WH, timeout=0),
        # Dot segments: URL handling would read ".." as the copier, and send it DELETE.
        lambda c: c.copiers.remove_follower(CP, ".."),
        lambda c: c.copiers.delete("."),
        lambda c: c.webhooks.retry_delivery(WH, ".."),
        lambda c: c.rules.get(""),
        lambda c: c.rules.update("", {}),
        lambda c: c.rules.delete(None),
        lambda c: c.rules.delete("."),
        lambda c: c.rules.lift_lock("..", {"confirm": True}),
        lambda c: c.rules.execution(".."),
        lambda c: c.rules.apply_preset("", APPLY_RULE_PRESET),
        lambda c: c.rules.apply_preset("..", APPLY_RULE_PRESET),
        lambda c: c.rules.executions(limit=True),
        lambda c: c.rules.clone({**CLONE_RULES, "monitor_only": float("nan")}),
        lambda c: c.rules.list(max_retries=-1),
        lambda c: c.rules.status(account=RA, timeout=0),
        lambda c: c.rules.lift_lock(RL, {"confirm": True}, timeout=0),
        lambda c: c.journal.trade(".."),
        lambda c: c.journal.update_day("", {}),
        lambda c: c.journal.trades(page=True),
        lambda c: c.hosted_eas.get(""),
        lambda c: c.hosted_eas.delete(RA, ".."),
        lambda c: c.hosted_eas.delete_chart("..", CHART),
        lambda c: c.hosted_eas.logs(RA, ""),
        lambda c: c.hosted_eas.logs(RA, "experts", current_run="yes"),
        lambda c: c.hosted_eas.read_data_file(RA, ""),
        lambda c: c.hosted_eas.delete_data_file(RA, None),
    ],
)
def test_bad_arguments_are_refused_before_sending(call: Call) -> None:
    clients = scripted()

    with pytest.raises(ValueError):
        call(clients.sync())

    assert clients.transport.requests == []


@pytest.mark.parametrize(
    ("options", "call", "seconds"),
    [
        # The gateway waits up to 90 s for the copier, rules and hosted EA services: their calls
        # outlast it.
        ({}, lambda c: c.copiers.engage_kill_switch(CP), 95.0),
        ({}, lambda c: c.copiers.status(CP), 95.0),
        ({}, lambda c: c.rules.list(), 95.0),
        ({}, lambda c: c.rules.preview(RULE_PREVIEW), 95.0),
        ({}, lambda c: c.rules.lift_lock(RL, {"confirm": True}), 95.0),
        ({}, lambda c: c.hosted_eas.list(), 95.0),
        ({}, lambda c: c.hosted_eas.control(RA, {"action": "restart"}), 95.0),
        ({}, lambda c: c.webhooks.list(), 40.0),
        ({}, lambda c: c.journal.trades(), 40.0),
        ({}, lambda c: c.journal.update_trade(JT, REVIEW), 40.0),
        ({"timeout": 10}, lambda c: c.copiers.engage_kill_switch(CP), 10.0),
        ({"timeout": 10}, lambda c: c.copiers.status(CP, timeout=3), 3.0),
        ({"timeout": 10}, lambda c: c.rules.status(account=RA), 10.0),
        ({}, lambda c: c.copiers.engage_kill_switch(CP, timeout=120), 120.0),
        ({}, lambda c: c.rules.delete(RL, timeout=120), 120.0),
    ],
)
@pytest.mark.parametrize("flavour", ["sync", "async"])
def test_each_group_has_its_default_timeout_unless_told_otherwise(
    options: dict[str, Any], call: Call, seconds: float, flavour: str
) -> None:
    clients = scripted(respond(200, {}))

    run(call, clients, flavour, **options)

    (request,) = clients.transport.requests
    assert request.extensions["timeout"] == httpx.Timeout(seconds).as_dict()


def test_a_preview_cap_is_a_number_or_its_text() -> None:
    clients = scripted(respond(200, {}), respond(200, {}))
    client = clients.sync()

    client.copiers.preview(master="acc_m", follower="acc_f", mode="fixed", value=0.5, max_lots="6")
    client.copiers.preview(master="acc_m", follower="acc_f", mode="fixed", value=0.5, max_lots=6)

    first, second = clients.transport.requests
    assert first.url.params["max_lots"] == second.url.params["max_lots"] == "6"


@pytest.mark.parametrize(
    ("status", "code", "message", "exception"),
    [
        (423, "rule_blocked", "The rule allows at most 3 open positions.", RuleBlocked),
        (
            403,
            "read_only",
            "The account is logged in with its investor (read-only) password, so it cannot trade.",
            ReadOnlyAccount,
        ),
    ],
    ids=["rule_blocked", "read_only"],
)
@pytest.mark.parametrize("flavour", ["sync", "async"])
def test_rule_blocked_and_read_only_on_a_trade_call_are_not_retried(
    status: int, code: str, message: str, exception: type[APIError], flavour: str
) -> None:
    body = {"error": code, "message": message}
    clients = scripted(respond(status, body))

    with pytest.raises(exception) as caught:
        run(
            lambda c: c.account(ACCOUNT).orders.place(
                symbol="EURUSD", type="buy", volume=0.1, type_filling="ioc"
            ),
            clients,
            flavour,
            max_retries=5,
        )

    assert (caught.value.status, caught.value.code, caught.value.body) == (
        status,
        code,
        body,
    )
    assert caught.value.idempotency_key is not None
    assert len(clients.transport.requests) == 1
    assert clients.clock.sleeps == []
