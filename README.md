# brokersocket

Python client for the Brokersocket API: trade MetaTrader 4 and 5 (MT4 and MT5) accounts hosted by
Brokersocket from Linux, macOS or Windows.

## Why

The terminal runs at Brokersocket, so your code runs anywhere Python does: one `pip install`, no
terminal on your machine, and typed answers.

| | The MetaTrader5 package | brokersocket |
| --- | --- | --- |
| Runs on | Windows only (its wheels on PyPI are all `win_amd64`, checked 9 Nov 2026) | Linux, macOS, Windows |
| Needs | An MT5 terminal running on the same machine | A Brokersocket account; the terminal is hosted |
| Accounts | MT5 | MT5 and MT4, through the same calls |

## Install

```bash
pip install brokersocket
```

Python 3.10 or later. Its dependency is [httpx](https://www.python-httpx.org).

## Quickstart

Make your workspace's API key on the dashboard's **API key** page, where your accounts' ids are
listed too, and put the key in `BROKERSOCKET_API_KEY`. Use a demo account while you try things.

On MT5 each symbol allows its own filling modes, and MT5 rejects an order with any other (retcode
10030), so read them, and the smallest volume, from the symbol rather than assuming one. MT4 has no
filling modes (`filling_modes` is `[]`): leave `type_filling` out there.

```python
from brokersocket import Brokersocket

client = Brokersocket()  # reads BROKERSOCKET_API_KEY
acct = client.account("acc_01m6tx3k9f2qw8r7bznd5yvh4c")

account = acct.get()
print(account["platform"], account["balance"])
eurusd = acct.symbols.get("EURUSD")
volume = eurusd["volume_min"]
# MT5: a filling mode the symbol allows. MT4: None, which leaves type_filling out.
filling = eurusd["filling_modes"][0] if account["platform"] == "mt5" else None

order = acct.orders.place(symbol="EURUSD", type="buy", volume=volume, type_filling=filling)
if order.outstanding:  # pending or unknown: it may still execute
    order = acct.requests.wait(order.id)

if order.accepted and order.result["deal"]:  # the trade server took it and made a deal: filled
    print("filled:", order.result["deal"], "at", order.result["price"])
    # On a hedging account the position's ticket is the order's.
    position = order.result["position"] or order.result["order"]
    closed = acct.positions.close(position, volume=volume, type_filling=filling)
    print("closed:", closed.state)
elif order.state == "rejected":
    print("rejected:", order.retcode_name)
else:
    print(order.state, order.message)
```

Answers are plain dicts, typed with `TypedDict`s from the API's OpenAPI document
(`brokersocket.types`), so they go straight into anything that takes dicts:

```python
from brokersocket import Brokersocket

acct = Brokersocket().account("acc_01m6tx3k9f2qw8r7bznd5yvh4c")

# History ranges are the broker's server time in seconds, both ends included, not UTC: take
# them from the account's server_time (None until its terminal has reported).
now = acct.get()["server_time"]
if now is not None:
    deals = acct.history.deals(now - 86400, now)  # the last 24 hours
    profit = sum(deal["profit"] for deal in deals)
    print(len(deals), "deals,", profit)
```

## Order outcomes

Each trade call (`orders.place`, `orders.modify`, `orders.cancel`, `positions.close`,
`positions.close_by`, `positions.set_levels`) is one trade request to the account's terminal, sent
once and recorded as
a request (`req_...`). The call returns that request as a `TradeRequest`, **whatever its state**:
a rejection is a result, not an exception. `acct.requests.get(id)` looks one up, and
`acct.requests.wait(id, timeout=30)` looks it up until it is final or the time is up, then
returns it as it stands; it never raises for "still pending" and never sends anything.

A `TradeRequest` has `id`, `state`, `sent`, `result`, `message`, `error`, `settlement`, the
whole body as `raw`, the `idempotency_key` it was sent with and the `http_status`, plus
`accepted`, `final`, `outstanding`, `retcode` and `retcode_name`.

```python
from brokersocket import Brokersocket

acct = Brokersocket().account("acc_01m6tx3k9f2qw8r7bznd5yvh4c")

request = acct.requests.get("req_5f0c2a9e41d7b3a8c6e2f190")
match request.state:
    case "completed" | "placed" | "partial":
        if request.result["deal"]:
            print("filled: deal", request.result["deal"])
        else:  # a pending order placed, or a change made: no deal
            print("done, no deal: order", request.result["order"])
    case "rejected":
        print("MT5 rejected it:", request.retcode, request.retcode_name)
    case "pending" | "unknown":
        print("no outcome yet: it may still execute")
    case _:
        print(request.state, request.message)
```

| `state` | Meaning |
| --- | --- |
| `completed` | MT5 completed the request (retcode 10009). Not necessarily a fill: see below. Final. |
| `placed` | MT5 placed it (retcode 10008), such as a pending order. Final. |
| `partial` | MT5 completed part of it (retcode 10010). Final. |
| `rejected` | MT5 rejected it: `retcode` says why. Final. |
| `pending` | Sent, no answer from the trade server yet. Never sent again. |
| `unknown` | No answer within 130 seconds: it may have executed. Settled by proof only. |
| `not_sent` | The terminal didn't send it: `result["error"]` says why. Final. |
| `not_executed` | Was `unknown`, settled as never executed (`settlement` says by whom). Final. |
| `executed` | Was `unknown`, settled as executed by the account's owner. Final. |

`completed` means MT5 completed the request, whatever it was: a market order filled, but also a
pending order placed, an order modified or cancelled, or stops set. So `accepted` (completed,
placed or partial) says MT5 took the request, not that anything filled. A fill shows as a deal:
`result["deal"]` is non-zero (and `sent["action"]` is `"deal"`). A pending order that was placed
has `result["order"]` set and `result["deal"]` 0.

`raise_for_state()` raises `TradeNotAccepted` for `rejected`, `not_sent` and `not_executed`, for
those who prefer exceptions. `orders.check(...)` is MT5's dry run of an order and sends nothing to
the broker; it is MT5 only (an MT4 account raises `InvalidRequest`, code `not_supported_on_mt4`). A
state this SDK doesn't know yet comes through as its string,
neither accepted nor final. See [Errors and retcodes](https://docs.brokersocket.com/errors).

## MT4 and MT5

The calls are the same for MT5 and MT4 accounts, and `acct.get()["platform"]` says which an account
is (`"mt5"` or `"mt4"`). Fields are MT5's, with readable values, on MT4 accounts too. Where MT4
differs:

- `type_filling` is optional on MT4 and ignored there (a symbol's `filling_modes` is `[]`). On MT5
  it is required.
- `orders.check`, stop-limit orders (`buy_stop_limit`, `sell_stop_limit`, `stoplimit`) and
  `type_time` `"day"` or `"specified_day"` are MT5 only: an MT4 account raises `InvalidRequest`
  with code `not_supported_on_mt4`, and nothing is sent.
- `magic`, `deviation` and tickets go up to 2147483647, and `magic` from 2000000000 to 2147483647 is
  kept by Brokersocket (`InvalidRequest`, code `magic_reserved`).
- A trade's `result["retcode"]` is the MT5 retcode MT4's error maps to, and `result["mt4_error"]`
  and `result["mt4_error_text"]` are MT4's own error.
- A partial close gives the remaining volume a new ticket, `result["remainder_ticket"]`: use it for
  the position from then on.
- In `history.deals`, a closing deal's `ticket` and `order` are MT4's ticket + 4294967296; an
  opening deal keeps MT4's own ticket, and `position` is the root ticket of the position's chain.

## Closing everything

`acct.positions.close_all(...)` closes every open position that matches its filters (`symbol`,
`side`, `magic`), or all of them:

```python
from brokersocket import Brokersocket

acct = Brokersocket().account("acc_01m6tx3k9f2qw8r7bznd5yvh4c")

outcome = acct.positions.close_all(symbol="EURUSD", deviation=20)
print(outcome["flat"], len(outcome["closed"]), len(outcome["failed"]))
```

Each close is recorded under the call's idempotency key and the position's ticket, so the same key
never sends a second close for a position. Its failures follow the trade calls' rules: if the call
may have reached the host and no answer came back, it raises `OutcomeUnknown` with the key, and
calling again with that key is safe.

## Bars

`acct.symbols.bars(...)` reads price bars (candles) from the terminal's history, oldest first:

```python
from brokersocket import Brokersocket

acct = Brokersocket().account("acc_01m6tx3k9f2qw8r7bznd5yvh4c")

for bar in acct.symbols.bars("EURUSD", timeframe="H1", count=100):
    print(bar["time"], bar["open"], bar["high"], bar["low"], bar["close"])
```

`timeframe` is one of `M1`, `M5`, `M15`, `M30`, `H1`, `H4`, `D1`, `W1` or `MN1`. `count` is a
whole number of at least 1 (100 if left out; the server accepts up to 1000); `from_` and `to` are
broker server time in seconds, both included. A symbol or bar size the terminal has not loaded yet
answers `HistorySyncing`: the SDK retries while `Retry-After` is present, and raises
`HistorySyncing` otherwise.

## Errors, retries and idempotency keys

An exception means there is no recorded request in hand. Every exception derives from
`BrokersocketError`. A refusal from the API is an `APIError` with `status`, `code` (the API's
`error`), `message`, `body` and `raw`, and a subclass for each kind: `AuthenticationError`,
`NotFound`, `InvalidRequest`, `SymbolBusy`, `KillSwitchEngaged`, `BillingHold`,
`AccountUnavailable`, `EngineBusy`, `Unavailable`, `TerminalTimeout`, `TerminalError`, `NoPrice`
and the rest. A network failure is an `APIConnectionError` (or `APITimeoutError`). None of
these, raised from a trade call, means anything was sent, with one exception:

**`OutcomeUnknown`** means the trade may have reached the account's host and no answer came
back. It may have executed. It carries the `idempotency_key` the call sent and the last error as
`cause`. Call again with the same key: you get the recorded request if there is one, and the
trade is sent if it never arrived. Or read positions and history first.

Every trade call sends an `Idempotency-Key`: a new one per call, the same one on every retry
inside the call. Calls that fail in a way worth repeating (the host busy or away, a dropped
connection, an answer that isn't the API's JSON, `symbol_busy` or `history_syncing` with
`Retry-After`) are tried
again, twice by default, waiting 0.5 s and then 1 s (or what `Retry-After` says), and no new
attempt starts 60 seconds after the first: a market order sent minutes late is not what you
asked for. Refusals that won't change, such as a bad key or `kill_switch_engaged`, are raised at
once.

To survive a crash or a cancellation, make the key yourself and save it before sending. After a
restart, the same call with the same key returns the recorded request instead of trading again.
Make a new key for every new trade, and never build one from the order's fields (such as
"buy-eurusd"): the key is the whole match, so a second order with the same key returns the first
one and sends nothing.

A key protects a trade only while Brokersocket keeps its request: until 7 days after its outcome is
known. After that the same key sends a new trade. So resolve a journal's open entries promptly,
and never replay an old one blindly: check positions and history first.

```python
import json
import pathlib

import brokersocket
from brokersocket import OutcomeUnknown, Brokersocket

acct = Brokersocket().account("acc_01m6tx3k9f2qw8r7bznd5yvh4c")
journal = pathlib.Path("orders.jsonl")


def note(entry: dict[str, object]) -> None:
    with journal.open("a") as file:
        file.write(json.dumps(entry) + "\n")


eurusd = acct.symbols.get("EURUSD")
volume = eurusd["volume_min"]
filling = eurusd["filling_modes"][0] if acct.get()["platform"] == "mt5" else None  # None on MT4
key = brokersocket.new_key()
note({"key": key, "symbol": "EURUSD", "volume": volume})  # saved before it is sent

try:
    order = acct.orders.place(
        symbol="EURUSD", type="buy", volume=volume, type_filling=filling, idempotency_key=key
    )
except OutcomeUnknown as error:
    # The entry stays open: after a restart, resolve it with the same key.
    print("may have executed; call again with", error.idempotency_key)
else:
    if order.final:
        note({"key": key, "request": order.id, "state": order.state})  # resolved
    else:
        print("no outcome yet: wait for", order.id, "before closing the entry")
    print(order.id, order.state)
```

Timeouts and retries can be set on the client, or per call:

```python
from brokersocket import Brokersocket

client = Brokersocket(timeout=20, max_retries=4, retry_deadline=30)  # timeout is per attempt
acct = client.account("acc_01m6tx3k9f2qw8r7bznd5yvh4c")
print(acct.kill_switch.get(max_retries=0)["engaged"])
```

The kill switch closes every position and cancels every pending order, and refuses new exposure
until it is lifted. Engaging it again retries whatever is left:

```python
from brokersocket import AccountUnavailable, Brokersocket

acct = Brokersocket().account("acc_01m6tx3k9f2qw8r7bznd5yvh4c")
try:
    outcome = acct.kill_switch.engage(deviation=20)
    print("flat:", outcome["flat"])
except AccountUnavailable as error:
    print("engaged, but the terminal didn't answer:", error.kill_switch)
```

## Sync and async

`Brokersocket` is synchronous; `AsyncBrokersocket` has the same calls, awaited.

```python
import asyncio

from brokersocket import AsyncBrokersocket


async def main() -> None:
    async with AsyncBrokersocket() as client:
        acct = client.account("acc_01m6tx3k9f2qw8r7bznd5yvh4c")
        account, positions = await asyncio.gather(acct.get(), acct.positions.list())
        print(account["equity"], len(positions))


asyncio.run(main())
```

Keep the key on your server: the API doesn't answer browsers, and the key is never logged or put
in an error message by this SDK.

## Links

- Docs: [Quickstart](https://docs.brokersocket.com/quickstart),
  [API reference](https://docs.brokersocket.com/api/place-an-order),
  [Errors and retcodes](https://docs.brokersocket.com/errors)
- [MCP server](https://docs.brokersocket.com/mcp) for AI apps
- [Changelog](CHANGELOG.md)

## Versioning and support

Versions follow semver and are 0.x for now: until 1.0, a minor release (0.2, 0.3) may change
the API of this SDK, and the changelog says how. Report bugs in this SDK on
[GitHub issues](https://github.com/brokersocket/brokersocket-python/issues). Questions about your account
or billing go to [support@brokersocket.com](mailto:support@brokersocket.com).

## Licence

MIT. See [LICENSE](LICENSE).

MetaTrader is a trademark of MetaQuotes Ltd. Brokersocket is not affiliated with MetaQuotes.
