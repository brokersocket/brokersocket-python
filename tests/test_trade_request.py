"""TradeRequest: what each state means for a caller, from the document's own examples."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from brokersocket import TradeNotAccepted, TradeRequest
from brokersocket.types import TradeResult

LOOKUPS = json.loads(
    (Path(__file__).resolve().parent / "fixtures" / "spec" / "request.json").read_text()
)["200"]
CASES = json.loads(
    (Path(__file__).resolve().parent.parent / "conformance" / "call-cases.json").read_text()
)["bodies"]


# body, accepted, final, outstanding, retcode, raises
STATES = [
    ("request_completed", True, True, False, 10009, False),
    ("request_placed", True, True, False, 10008, False),
    ("request_partial", True, True, False, 10010, False),
    ("request_rejected", False, True, False, 10016, True),
    ("request_pending", False, False, True, None, False),
    ("request_unknown", False, False, True, None, False),
    ("request_not_sent", False, True, False, None, True),
    ("request_not_executed_evidence", False, True, False, None, True),
    ("request_not_executed_operator", False, True, False, None, True),
    ("request_executed", False, True, False, None, False),
    ("request_future_state", False, False, False, None, False),
]


@pytest.mark.parametrize(("name", "accepted", "final", "outstanding", "retcode", "raises"), STATES)
def test_states(
    name: str, accepted: bool, final: bool, outstanding: bool, retcode: int | None, raises: bool
) -> None:
    body: Any = CASES[name]
    request = TradeRequest(body, http_status=200)

    assert (request.accepted, request.final, request.outstanding) == (accepted, final, outstanding)
    assert request.retcode == retcode
    assert request.raw is body
    assert request.id == body["request"]
    assert request.state == body["state"]
    if raises:
        with pytest.raises(TradeNotAccepted) as caught:
            request.raise_for_state()
        assert caught.value.request is request
    else:
        assert request.raise_for_state() is request


def test_retcode_comes_only_from_the_trade_result() -> None:
    rejected = TradeRequest(LOOKUPS["trade_rejected"])
    not_sent = TradeRequest(LOOKUPS["not_sent"])

    assert rejected.retcode_name == rejected.result["retcode_name"]
    assert not_sent.result["error"]
    assert (not_sent.retcode, not_sent.retcode_name) == (None, None)


def test_every_documented_lookup_reads() -> None:
    for body in LOOKUPS.values():
        request = TradeRequest(body)
        assert request.state == body["state"]
        assert request.idempotency_key is None


def test_an_mt4_rejection_reads_like_an_mt5_one() -> None:
    # MT4's own error comes beside the MT5 retcode it maps to; the retcode drives the state.
    result: TradeResult = {
        "retcode": 10019,
        "retcode_name": "TRADE_RETCODE_NO_MONEY",
        "comment": "not enough money",
        "order": 0,
        "deal": 0,
        "position": 0,
        "volume": 0,
        "price": 0,
        "bid": 1.0841,
        "ask": 1.08412,
        "retcode_external": 0,
        "mt4_error": 134,
        "mt4_error_text": "not enough money",
        "remainder_ticket": 0,
    }
    body: Any = {**LOOKUPS["trade_rejected"], "result": result}

    request = TradeRequest(body, http_status=422)

    assert (request.retcode, request.retcode_name) == (10019, "TRADE_RETCODE_NO_MONEY")
    assert (request.result["mt4_error"], request.result["mt4_error_text"]) == (
        134,
        "not enough money",
    )
    with pytest.raises(TradeNotAccepted):
        request.raise_for_state()
