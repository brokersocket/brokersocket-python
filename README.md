# brokersocket

[Website](https://brokersocket.com) · [Try the API](https://brokersocket.com/metatrader-rest-api) · [Documentation](https://docs.brokersocket.com/sdks) · [Free sandbox](https://app.brokersocket.com/register)

Python client for the Brokersocket API: trade MetaTrader 5, MetaTrader 4 and cTrader accounts
hosted by Brokersocket from Linux, macOS or Windows, and use the Trade copier, webhooks, Rules,
the Trade journal and Hosted EAs.

## Why

The terminal (or cTrader connection) runs at Brokersocket, so your code runs anywhere Python does:
one `pip install`, no terminal on your machine, and typed answers. It covers every call in the API
document (21 account calls, 18 Trade copier calls, 13 webhook calls, 13 rules calls, 8 Trade
journal calls and 19 Hosted EA calls) and the price stream.

| | The MetaTrader5 package | brokersocket |
| --- | --- | --- |
| Runs on | Windows only (its wheels on PyPI are all `win_amd64`, checked Nov 9, 2026) | Linux, macOS, Windows |
| Needs | An MT5 terminal running on the same machine | A Brokersocket account; the terminal is hosted |
| Accounts | MT5 | MT5, MT4 and cTrader, through the same calls |

## Install

```bash
pip install brokersocket
```

Python 3.10 or later. Its dependencies are [httpx](https://www.python-httpx.org), and
[websockets](https://websockets.readthedocs.io) for the price stream.

## Quickstart

Make your workspace's API key on the dashboard's **API key** page, where your accounts' ids are
listed too, and put the key in `BROKERSOCKET_API_KEY`. Try this on a demo account, and a hedging
one: on a netting account an order adds to the symbol's existing position, and closing that would
close more than this script opened. The script refuses any other account, and closes only the
position its own order opened, found by its ticket.

On MT5 each symbol allows its own filling modes, and MT5 rejects an order with any other (retcode
10030). An order or close that leaves `type_filling` out takes a mode its symbol allows, and
`sent["type_filling"]` says which, so the script names none. Read the smallest volume from the
symbol rather than assuming one. MT4 has no filling modes (`filling_modes` is `[]`), and cTrader
fills a market order `ioc` only, its default: leave `type_filling` out there too.

```python
from brokersocket import Brokersocket

client = Brokersocket()  # reads BROKERSOCKET_API_KEY
acct = client.account("acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f")

account = acct.get()
print(account["platform"], account["balance"])
if account["trade_mode"] != "demo" or account["margin_mode"] != "hedging":
    raise SystemExit(
        f"Not a demo hedging account: {account['trade_mode']}, {account['margin_mode']}"
    )
volume = acct.symbols.get("EURUSD")["volume_min"]

order = acct.orders.place(symbol="EURUSD", type="buy", volume=volume)  # the symbol's filling
if order.outstanding:  # pending or unknown: it may still execute
    order = acct.requests.wait(order.id)

if order.accepted and order.result["deal"]:  # the trade server took it and made a deal: filled
    print("filled:", order.result["deal"], "at", order.result["price"])
    # The position this order opened: cTrader gives its ticket in result["position"], and on MT5
    # and MT4 a hedging position takes the ticket of the order that opened it.
    opened = order.result["position"]
    if not opened and account["platform"] != "ctrader":
        opened = order.result["order"]
    position = next((p for p in acct.positions.list() if p["ticket"] == opened), None)
    if position is None:
        print("no open position from this order: read positions before closing anything")
    else:
        closed = acct.positions.close(opened, volume=position["volume"])
        print("closed:", closed.state, closed.realised)
elif order.state == "rejected":
    print("rejected:", order.retcode_name)
else:
    print(order.state, order.message)
```

Answers are plain dicts, typed with `TypedDict`s from the API's OpenAPI document
(`brokersocket.types`), so they go straight into anything that takes dicts:

```python
from brokersocket import Brokersocket

acct = Brokersocket().account("acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f")

# History ranges are the account's server time in seconds, both ends included: the broker's on
# MT5 and MT4, UTC on cTrader. Take them from server_time (None until the account has reported).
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

A `TradeRequest` has `id`, `state`, `sent`, `result`, `realised`, `message`, `error`,
`settlement`, the whole body as `raw`, the `idempotency_key` it was sent with and the
`http_status`, plus `accepted`, `final`, `outstanding`, `retcode` and `retcode_name`.

```python
from brokersocket import Brokersocket

acct = Brokersocket().account("acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f")

request = acct.requests.get("req_5f0c2a9e41d7b3a8c6e2f190")
match request.state:
    case "completed" | "placed" | "partial":
        if request.result["deal"]:
            print("filled: deal", request.result["deal"])
        else:  # a pending order placed, or a change made: no deal
            print("done, no deal: order", request.result["order"])
    case "rejected":
        print("rejected:", request.retcode, request.retcode_name)
    case "pending" | "unknown":
        print("no outcome yet: it may still execute")
    case _:
        print(request.state, request.message)
```

| `state` | Meaning |
| --- | --- |
| `completed` | The trade server completed the request (retcode 10009). Not necessarily a fill: see below. Final. |
| `placed` | The trade server placed it (retcode 10008), such as a pending order. Final. |
| `partial` | The trade server completed part of it (retcode 10010). Final. |
| `rejected` | The trade server rejected it: `retcode` says why. Final. |
| `pending` | Sent, no answer from the trade server yet. Never sent again. |
| `unknown` | No answer within 130 seconds: it may have executed. Settled by proof only. |
| `not_sent` | The terminal didn't send it: `result["error"]` says why. Final. |
| `not_executed` | Was `unknown`, settled as never executed (`settlement` says by whom). Final. |
| `executed` | Was `unknown`, settled as executed by the account's owner. Final. |

On every platform the retcodes are MT5's. `completed` means the trade server completed the
request, whatever it was: a market order filled, but also a pending order placed, an order modified
or canceled, or stops set. So `accepted` (completed, placed or partial) says the trade server took
the request, not that anything filled. A fill shows as a deal:
`result["deal"]` is non-zero (and `sent["action"]` is `"deal"`). A pending order that was placed
has `result["order"]` set and `result["deal"]` 0.

`raise_for_state()` raises `TradeNotAccepted` for `rejected`, `not_sent` and `not_executed`, for
those who prefer exceptions. `orders.check(...)` is MT5's dry run of an order and sends nothing to
the broker; it is MT5 only (an MT4 account raises `InvalidRequest`, code `not_supported_on_mt4`, and
a cTrader one code `not_supported_on_ctrader`). A
state this SDK doesn't know yet comes through as its string,
neither accepted nor final. See [Errors and retcodes](https://docs.brokersocket.com/errors).

### What a close realized

A close (`positions.close`, `positions.close_by`) carries `realised`: what it realized, from the
broker's closing deals. So does, on a netting account, a market order naming no position, or a
pending order once it fills, since either may reduce, close or reverse the symbol's position. So
do the requests in a close-all's and the kill switch's `closed`, and a lookup. It is `None` when
the request is known to have closed nothing. Its `status` is one of:

| `status` | Meaning |
| --- | --- |
| `known` | Every closing deal is known: `profit`, `commission`, `swap` and `fee` are their totals, in `currency`, and `deals` their tickets. |
| `pending` | No answer yet, or the broker has not reported all of the deals yet: no amounts, never 0 in their place. |
| `unknown` | Its deals can't be told apart until the terminal's answer or the account's records name its order: no amounts. |

`realised` shows the request as it stood when the answer was made, so while it is `pending` or
`unknown`, look the request up again later (`acct.requests.get(id)`, or the same call with the same
idempotency key). A request recorded before `realised` existed may have none, or stay `pending`
or `unknown` for good: read its deals in `acct.history.deals(...)` instead.

```python
from brokersocket import Brokersocket

acct = Brokersocket().account("acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f")

closed = acct.requests.get("req_5f0c2a9e41d7b3a8c6e2f190")
realised = closed.realised
if realised is None:  # closed nothing, or recorded before realised existed
    print("no realised data: read its deals in acct.history.deals(...)")
elif "profit" in realised:  # status "known": every closing deal is in
    net = realised["profit"] + realised["commission"] + realised["swap"] + realised["fee"]
    print("realised", net, realised["currency"], "from deals", realised["deals"])
else:  # "pending" or "unknown": no amounts yet, look it up again later
    print("realised", realised["status"], "so far deals", realised["deals"])
```

## MT5, MT4 and cTrader

The calls are the same for MT5, MT4 and cTrader accounts, and `acct.get()["platform"]` says which
an account is (`"mt5"`, `"mt4"` or `"ctrader"`; it never changes once the account exists). Fields
are MT5's, with readable values, on every platform. On MT5 and cTrader a `magic` from 0 to
2^52 - 1 is yours, and from 2^52 to 2^53 - 1 is kept by Brokersocket (`InvalidRequest`, code
`magic_reserved`).

On MT5, `type_filling` may be left out of `orders.place`, `orders.check` and `positions.close`
(all of a position or part of it): the symbol decides, and `sent["type_filling"]` says the mode
sent. A mode you name is sent as it is, with no symbol read. When the symbol leaves no mode to
pick, the call raises `InvalidRequest` with code `filling_unavailable`, and a symbol the broker
doesn't have raises `NotFound` with code `no_such_symbol`: nothing was sent. With the mode left
out of an order or a close, `TerminalError` and `TerminalTimeout` also mean nothing was sent (the
SDK first tries again with the same key). With a mode named, an order's `terminal_error` or
`terminal_timeout` and a close's `terminal_error` may follow a send, so they end in
`OutcomeUnknown`; a close's `TerminalTimeout` comes from reading its position, so nothing was
sent. `positions.close_all` and the kill switch pick each close's mode the same way but never
refuse for it: where the symbol leaves no mode to pick, the close goes with `"return"`.

Where MT4 differs:

- `type_filling` is optional on MT4 and ignored there (a symbol's `filling_modes` is `[]`). On MT5
  an order, check or close may leave it out and take its symbol's mode.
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

Where cTrader differs (you connect cTrader accounts with your cTrader ID in the dashboard, and
Brokersocket never sees the password):

- `orders.check`, `positions.close_by`, stop-limit orders, `type_time` `"day"` or
  `"specified_day"`, and `type_filling` `"fok"`, `"return"` or `"boc"` on a market order are not on
  cTrader: they raise `InvalidRequest` with code `not_supported_on_ctrader`, and nothing is sent.
- `type_filling` is optional and `"ioc"` when left out; a symbol's `filling_modes` is `["ioc"]`. A
  pending order ignores it.
- `volume` must be a whole multiple of the symbol's `volume_step`, within `volume_min` and
  `volume_max`. Any other comes back `rejected` with retcode 10014, and nothing reaches the broker.
- `sl` and `tp` on a market order are set with the order, at the same distance from the fill as
  from the price asked for. Its result carries no levels: read them from `positions.list()`. A
  pending order's, a modify's and a `set_levels` result has `sl` and `tp` (0 for none).
- A refused trade's `result["ctrader_error"]` (such as `"MARKET_CLOSED"`) and
  `result["ctrader_error_text"]` are cTrader's own error, beside the MT5 retcode it maps to.
- Times are UTC: `server_time`, `time_msc`, history ranges and a pending order's `expiration`.
  History is read in windows of up to a week, and a range too long for one answer raises
  `RangeTooLarge`.

See [MT4 accounts](https://docs.brokersocket.com/mt4) and
[cTrader accounts](https://docs.brokersocket.com/ctrader) for the rest.

## Every call

The client covers all 92 operations of the
[API document](https://docs.brokersocket.com/openapi.json): the account calls on a handle from
`client.account(id)`, and the workspace's Trade copier, webhooks, Rules, Trade journal and Hosted
EAs on `client.copiers`, `client.webhooks`, `client.rules`, `client.journal` and
`client.hosted_eas`. `AsyncBrokersocket` has the same calls, awaited.

### Accounts

| Call | Method |
| --- | --- |
| The account | `acct.get()` |
| Positions | `acct.positions.list()`, `acct.positions.close(ticket, ...)`, `acct.positions.close_by(ticket, position_by)` (not on cTrader), `acct.positions.close_all(...)`, `acct.positions.set_levels(ticket, ...)` |
| Pending orders | `acct.orders.list()`, `acct.orders.place(...)`, `acct.orders.check(...)` (MT5 only), `acct.orders.modify(ticket, ...)`, `acct.orders.cancel(ticket)` |
| Requests | `acct.requests.get(id)`, and `acct.requests.wait(id)` until it is final |
| History | `acct.history.deals(from_, to)`, `acct.history.orders(from_, to)` |
| Symbols and prices | `acct.symbols.list()`, `acct.symbols.get(name)`, `acct.symbols.tick(name)`, `acct.symbols.bars(name, timeframe=...)` |
| Kill switch | `acct.kill_switch.get()`, `acct.kill_switch.engage(...)`, `acct.kill_switch.lift()` |
| Live prices | `acct.prices.stream(symbols)`, a WebSocket: see [Price streaming](#price-streaming) |

### Trade copier

A copier's id is `cp_...`; a Follower's own id is `cf_...`, from the copier's `followers` (not its
account id). Bodies are dicts with the API's field names.

| Call | Method |
| --- | --- |
| Copiers | `client.copiers.list()`, `client.copiers.create(body)`, `client.copiers.get(copier)`, `client.copiers.update(copier, body)`, `client.copiers.delete(copier)` |
| Live status | `client.copiers.status(copier)` |
| Followers | `client.copiers.add_follower(copier, body)`, `client.copiers.change_follower(copier, follower, body)`, `client.copiers.remove_follower(copier, follower)` |
| A Follower's symbols, preview the lots | `client.copiers.follower_symbols(copier, follower)`, `client.copiers.put_follower_symbols(copier, follower, body)`, `client.copiers.rescan_follower_symbols(copier, follower)`, `client.copiers.preview(master=..., follower=..., mode=..., value=..., max_lots=...)` |
| The copier's kill switch | `client.copiers.engage_kill_switch(copier)`, `client.copiers.lift_kill_switch(copier)` |
| Copy trace and scorecard | `client.copiers.traces(copier, follower=..., code=..., result=..., cursor=..., limit=...)`, `client.copiers.trace(copier, trace)`, `client.copiers.scorecard(copier, days=..., follower=...)` |

### Webhooks

A webhook's id is `wh_...` and a delivery's `wdl_...`.

| Call | Method |
| --- | --- |
| Webhooks | `client.webhooks.list()`, `client.webhooks.create(body)`, `client.webhooks.get(webhook)`, `client.webhooks.update(webhook, body)`, `client.webhooks.delete(webhook)` |
| Secret, pause, resume, test | `client.webhooks.rotate_secret(webhook)`, `client.webhooks.pause(webhook)`, `client.webhooks.resume(webhook)`, `client.webhooks.test(webhook, body)` (the body is optional) |
| Deliveries | `client.webhooks.deliveries(webhook, event=..., account=..., status=..., before=..., limit=...)`, `client.webhooks.delivery(webhook, delivery)`, `client.webhooks.replay_delivery(webhook, delivery)`, `client.webhooks.retry_delivery(webhook, delivery)` |

### Rules

A rule's id is `rl_...` and an execution's `ev_...`. Bodies are dicts with the API's field names.

| Call | Method |
| --- | --- |
| Rules | `client.rules.list(account=..., scope=..., status=...)`, `client.rules.create(body)`, `client.rules.preview(body)`, `client.rules.get(rule)`, `client.rules.update(rule, body)`, `client.rules.delete(rule)` |
| Status and locks | `client.rules.status(account=...)`, `client.rules.lift_lock(rule, body)` (send `{"confirm": True}`) |
| Preset packs and cloning | `client.rules.presets()`, `client.rules.apply_preset(pack, body)`, `client.rules.clone(body)` |
| Execution log | `client.rules.executions(account=..., rule=..., outcome=..., since=..., cursor=..., limit=...)`, `client.rules.execution(execution)` |

### Trade journal

A trade's id is `jt_...`, a playbook's `pb_...`, a tag's `tg_...`, and a date is `YYYY-MM-DD`.

| Call | Method |
| --- | --- |
| Trades | `client.journal.trades(account=..., currency=..., symbol=..., side=..., outcome=..., playbook=..., tag=..., source=..., review=..., from_=..., to=..., tz=..., q=..., page=..., per_page=...)`, `client.journal.trade(trade_id)`, `client.journal.update_trade(trade_id, body)` |
| Statistics | `client.journal.stats(account=..., currency=..., symbol=..., side=..., outcome=..., playbook=..., tag=..., source=..., review=..., from_=..., to=..., tz=..., q=...)` |
| Playbooks and tags | `client.journal.playbooks()`, `client.journal.tags()` |
| Days | `client.journal.day(date, account=..., tz=...)`, `client.journal.update_day(date, body, account=..., tz=...)` |

### Hosted EAs

MT5 and MT4 accounts only. An account id is `acc_...`, and EA file and chart ids come from
`client.hosted_eas.get(account)`.

| Call | Method |
| --- | --- |
| Accounts and logs | `client.hosted_eas.list()`, `client.hosted_eas.get(account)`, `client.hosted_eas.logs(account, kind, since_ms=..., current_run=..., chart=..., problems_only=..., limit=...)` |
| Grants | `client.hosted_eas.create_compile_url(body)`, `client.hosted_eas.create_upload_url(account, body)` |
| EA files | `client.hosted_eas.attach(account, body)`, `client.hosted_eas.replace(account, file, body)`, `client.hosted_eas.rollback(account, file, body)`, `client.hosted_eas.update_urls(account, file, body)`, `client.hosted_eas.delete(account, file)` |
| Charts | `client.hosted_eas.attach_chart(account, file, body)`, `client.hosted_eas.update_chart(account, chart, body)`, `client.hosted_eas.delete_chart(account, chart)` |
| Trading and control | `client.hosted_eas.update_auto_trading(account, body)`, `client.hosted_eas.control(account, body)` |
| Data files | `client.hosted_eas.data_files(account)`, `client.hosted_eas.commit_data_file(account, body)`, `client.hosted_eas.read_data_file(account, path)` (returns `bytes`), `client.hosted_eas.delete_data_file(account, path)` |
| Helpers | `client.hosted_eas.compile(sources, platform=..., grant=..., entry_file=...)`, `client.hosted_eas.download_compiled(download_url)` (returns `bytes`), `client.hosted_eas.upload_files(account, files)` |

Query arguments are keywords, and any left out are not sent. Answers are the API's JSON as it is
(except `read_data_file` and `download_compiled`, which return raw `bytes`), envelopes included:
`copiers.list()` answers a `CopierList` (`{"copiers": [...]}`), `webhooks.list()` a `WebhookList`
(`{"webhooks": [...]}`), `rules.list()` a `RuleList` (`{"rules": [...]}`), `journal.trades()` a
`JournalTradePage` (`{"trades": [...], "totals": {...}}`), `hosted_eas.list()` an `EaAccountList`,
and a cursor page answers `next`, `None` on the last page: pass it as `cursor=` to
`copiers.traces` or `rules.executions`, or as `before=` to `webhooks.deliveries`, for the page
after. Each call's fields, answers and refusals are in the API references for
[copiers](https://docs.brokersocket.com/api/copiers),
[Rules](https://docs.brokersocket.com/api/rules-api),
[Journal](https://docs.brokersocket.com/journal) and
[Hosted EAs](https://docs.brokersocket.com/hosted-eas).

## Closing everything

`acct.positions.close_all(...)` closes every open position that matches its filters (`symbol`,
`side`, `magic`), or all of them:

```python
from brokersocket import Brokersocket

acct = Brokersocket().account("acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f")

outcome = acct.positions.close_all(symbol="EURUSD", deviation=20)
print(outcome["flat"], len(outcome["closed"]), len(outcome["failed"]))
```

Each close is recorded under the call's idempotency key and the position's ticket, so the same key
never sends a second close for a position. Each entry in `closed` is a close sent, with its
request and what it realized so far; `failed` lists the positions nothing reached the broker for,
and why. Pending orders are left alone. Its failures follow the trade calls' rules: if the call
may have reached the host and no answer came back, it raises `OutcomeUnknown` with the key, and
calling again with that key is safe.

`cancel_pending=True` flattens the whole account: it cancels every pending order, closes every
position open after that (an order may fill while it is canceled), and reads the account again.
It takes no `symbol`, `side` or `magic` (`InvalidRequest`, nothing sent). The outcome adds
`cancellations` (each removal sent, a rejected one included), `cancel_failed` (each order nothing
reached the broker for) and `orders_remaining`. It closes everything on the account, so the
example refuses any account but a demo one: try it there first.

```python
from brokersocket import Brokersocket, new_key

acct = Brokersocket().account("acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f")

account = acct.get()
if account["trade_mode"] != "demo":
    raise SystemExit(f"Not a demo account: {account['trade_mode']}")

key = new_key()  # save it before sending, to retry what never reached the broker
outcome = acct.positions.close_all(cancel_pending=True, idempotency_key=key)
if outcome["flat"]:
    print("flat: no position or pending order, no outstanding trade that could add exposure")
else:
    for position in outcome["failed"]:
        print("position", position["position"], "not sent:", position["error"])
    for order in outcome.get("cancel_failed", []):
        print("order", order["order"], "not sent:", order["error"])
    print(outcome["message"])
```

`flat` is true only when that last read finds no position and no pending order, and no trade that
could add exposure is without a known outcome. So `remaining` and `orders_remaining` can both be 0
while `flat` is false: `message` then names those trades. To finish the job:

- Call again with the **same key and the same arguments** to send only what never reached the
  broker (the entries in `failed` and `cancel_failed`). It never resends what the first call sent,
  and never touches a position or order opened since. Other arguments with that key raise
  `InvalidRequest` (`idempotency_key_reused`).
- Call with a **new key** to read the account again and close whatever is open then: a close or
  cancellation the broker rejected, or a position a trade without a known outcome opened when it
  filled.

## Bars

`acct.symbols.bars(...)` reads price bars (candles) from the terminal's history, oldest first:

```python
from brokersocket import Brokersocket

acct = Brokersocket().account("acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f")

for bar in acct.symbols.bars("EURUSD", timeframe="H1", count=100):
    print(bar["time"], bar["open"], bar["high"], bar["low"], bar["close"])
```

`timeframe` is one of `M1`, `M5`, `M15`, `M30`, `H1`, `H4`, `D1`, `W1` or `MN1`. `count` is a
whole number of at least 1 (100 if left out; the server accepts up to 1000); `from_` and `to` are
the account's server time in seconds (UTC on cTrader), both included. A symbol or bar size the terminal has not loaded yet
answers `HistorySyncing`: the SDK retries while `Retry-After` is present, and raises
`HistorySyncing` otherwise.

## Errors, retries and idempotency keys

An exception means there is no recorded request in hand. Every exception derives from
`BrokersocketError`. A refusal from the API is an `APIError` with `status`, `code` (the API's
`error`), `message`, `body` and `raw`, and a subclass for each kind: `AuthenticationError`,
`PaymentRequired`, `NotFound`, `InvalidRequest`, `Conflict`, `SymbolBusy`, `RateLimited`,
`KillSwitchEngaged`, `RuleBlocked`, `ReadOnlyAccount`, `BillingHold`, `AccountUnavailable`,
`EngineBusy`, `Unavailable`, `TerminalTimeout`, `TerminalError`, `NoPrice` and the rest.
`PaymentRequired` is a `402 payment_required` on a Hosted EA change for an account whose Hosted EAs
are not paid for (distinct from `BillingHold`, 423); nothing was changed. `ReadOnlyAccount` is a
`403 read_only`: the account is logged in with its investor (read-only) password, so it can't trade
or engage the kill switch; nothing was sent, and reads still work. Change the account's password to
its trading (master) password to trade. A cTrader account connected with read-only access gets it
too: connect its cTrader ID again with trading access. `RateLimited` is a `429 rate_limited`,
over the gateway's request rate or with too many reads in progress on one account (or `busy` from
the compile or upload service); nothing was sent, and its `retry_after` is the wait in seconds.
Every account call (reads, order checks, the kill switch and trade calls), `rules.preview`,
`hosted_eas.download_compiled`, and the copier, webhook, rules, journal and hosted EA reads wait
that long and try again on their own; copier, webhook, rules, journal and hosted EA changes,
compiles and uploads never do. A network failure is an `APIConnectionError` (or `APITimeoutError`).
None of these, raised from a trade call, means anything was sent, with one exception:

**`OutcomeUnknown`** means the trade may have reached the account's host and no answer came
back. It may have executed. It carries the `idempotency_key` the call sent and the last error as
`cause`. Call again with the same key: you get the recorded request if there is one, and the
trade is sent if it never arrived. Or read positions and history first.

Every trade call sends an `Idempotency-Key`: a new one per call, the same one on every retry
inside the call. Calls that fail in a way worth repeating (the host busy or away, a dropped
connection, an answer that isn't the API's JSON, `symbol_busy`, `rate_limited` or
`history_syncing` with `Retry-After`) are tried
again, twice by default, waiting 0.5 s and then 1 s (or what `Retry-After` says), and no new
attempt starts 60 seconds after the first: a market order sent minutes late is not what you
asked for. Refusals that won't change, such as a bad key, `kill_switch_engaged`,
`rule_blocked` or `read_only`, are raised at once.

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

acct = Brokersocket().account("acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f")
journal = pathlib.Path("orders.jsonl")


def note(entry: dict[str, object]) -> None:
    with journal.open("a") as file:
        file.write(json.dumps(entry) + "\n")


eurusd = acct.symbols.get("EURUSD")
volume = eurusd["volume_min"]
key = brokersocket.new_key()
note({"key": key, "symbol": "EURUSD", "volume": volume})  # saved before it is sent

try:
    order = acct.orders.place(symbol="EURUSD", type="buy", volume=volume, idempotency_key=key)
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

Timeouts and retries can be set on the client, or per call. An attempt may take 40 seconds by
default (including webhook and Journal calls), and a copier, rules or Hosted EA call's 95 (the
gateway gives them up to 90, as they may wait on several hosts); a `timeout` you set replaces both
and applies per request:

```python
from brokersocket import Brokersocket

client = Brokersocket(timeout=20, max_retries=4, retry_deadline=30)  # timeout is per attempt
acct = client.account("acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f")
print(acct.kill_switch.get(max_retries=0)["engaged"])
```

The kill switch closes every position and cancels every pending order, and refuses new exposure
until it is lifted. Engaging it again retries whatever is left:

```python
from brokersocket import AccountUnavailable, Brokersocket

acct = Brokersocket().account("acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f")
try:
    outcome = acct.kill_switch.engage(deviation=20)
    print("flat:", outcome["flat"])
except AccountUnavailable as error:
    print("engaged, but the terminal didn't answer:", error.kill_switch)
```

On an account with Hosted EAs, new orders are blocked first, then the EAs are stopped, then
pending orders are canceled and positions closed. When the EAs can't be stopped, `engage` tries
again, then raises `Unavailable` with the code `hosted_ea_not_stopped`: the switch is engaged and
blocks new orders, but nothing was canceled or closed, and the EAs may still be trading. The switch
view is in `error.body["kill_switch"]`. Engage it again shortly to stop them and close what is open.

## Trade copier

The Trade copier copies one account's trades, the Master's, to up to 20 Followers in the same
workspace, MT5, MT4 and cTrader in any mix, each sized for its own balance. The calls act for the
key's workspace, with no prompt to confirm, so know what each does to positions before you
automate it:

- **Nothing copies on a symbol until its mapping is confirmed.** Exact matches are confirmed when a
  Follower joins; read the rest with `follower_symbols` and confirm them with
  `put_follower_symbols`.
- **Pausing keeps closes flowing; removing and deleting don't.** `update(copier, {"status":
  "paused"})`, or `change_follower(copier, follower, {"enabled": False})`, stops new copies while
  closes and reductions of copied positions still reach the Followers. `change_follower(copier,
  follower, {"resume": True})` resumes a Follower paused by `conflict` or `spec_drift`.
  `remove_follower` and `delete` stop everything: copied positions stay open and nothing manages
  them any more.
- **The copier's kill switch closes positions.** `engage_kill_switch(copier)` closes every copied
  position on every Follower and skips new copies until `lift_kill_switch(copier)`; the Master is
  not touched, and lifting reopens nothing. An account's own kill switch is `acct.kill_switch`.
- **A change is sent once.** Copier, webhook, rules, journal and hosted EA changes (every call but
  their reads, `rules.preview` and `hosted_eas.download_compiled`), along with compiles and
  uploads, take `timeout` and no `max_retries`, and are never repeated: they carry no idempotency
  key, so if one raises `APIConnectionError` or `Unavailable` (`control_unavailable` or
  `host_unavailable`), the change may have been made. Read it back before you send it again. Their
  reads retry like the account reads.

The workspace's sandbox account can't be part of a copier, as Master or Follower: its prices are
simulated. To try one, use broker demo accounts, which can be either. This reads what your copiers
did last:

```python
from brokersocket import Brokersocket

client = Brokersocket()

for copier in client.copiers.list()["copiers"]:
    traces = client.copiers.traces(copier["id"], limit=5)["traces"]
    print(copier["name"], copier["status"], len(traces), "recent copies")
    for trace in traces:
        print(trace["master_symbol"], trace["result"], trace["code"], trace["delay_ms"], "ms")
```

`client.copiers.preview(master=..., follower=..., mode=..., value=...)` shows what a 1.00 lot
Master trade would be on a Follower before you add it, and stores nothing. `status(copier)` asks
every host for its positions and each Follower's copy status, and `scorecard(copier, days=7)` sums
up delay, fill rate and slippage. For daily loss or drawdown limits, set an account rule
(`daily_loss` or `max_drawdown`) with `client.rules`. A refusal raises `NotFound` (`not_found`),
`InvalidRequest` (`invalid`, with each field's messages in `body["errors"]` by the field's path,
such as `"followers.0.settings.sizing.value"`), `Conflict` (`conflict`: the copier doesn't allow it
now) or `Unavailable` (`host_unavailable`: a host didn't answer). See the
[Trade copier guide](https://docs.brokersocket.com/trade-copier) for sizing, stops and stale
guards.

## Rules

Rules watch positions or a whole account and act when a trigger or limit is reached. A live rule can
move stops, close positions and lock an account, with no prompt to confirm: start with
`monitor_only: True` (a dry run recorded in the Execution log) or check a definition with `preview`,
which stores nothing. Rules act for the key's workspace, on the accounts you name.

- **Changes are sent once.** `create`, `update`, `delete`, `lift_lock`, `apply_preset` and `clone`
  are never repeated: if one raises `APIConnectionError` or `Unavailable`, it may have been made, so
  read the rule back before sending it again. Reads and `preview` retry like the account reads.
- **Lifting a lock needs confirmation.** `client.rules.lift_lock(rule, {"confirm": True})` lifts the
  rule's lock, and the SDK never fills `confirm` in. Trading opens again if no other lock is held.
  The rule is suspended until its next reset (a session rule until the closed window ends), except
  `max_drawdown`, which restarts from the current equity instead. A host that doesn't answer raises
  `Unavailable` (`host_unavailable`) with the lock's state unknown, so read the rule before trying
  again. `acct.kill_switch.lift()` removes only the manual lock and answers `engaged: True` while a
  rule still holds the switch.
- **Orders past a rule's limit are refused.** They raise `RuleBlocked` (`rule_blocked`, 423), never
  retried, with the rule and its limit in `message`. Closing positions, canceling orders and setting
  stops still work.

```python
from brokersocket import Brokersocket

client = Brokersocket()

for rule in client.rules.list()["rules"]:
    print(rule["name"], rule["template"], rule["status"])

for account in client.rules.status()["accounts"]:
    print(account["account"]["name"], account["connected"], len(account["rules"]), "rules")
```

Refusals raise `NotFound` (`not_found`), `InvalidRequest` (`invalid`, with each field's messages in
`body["errors"]` by path such as `"stages.0.when.value"`), `Conflict` (`conflict`) or `Unavailable`
(`host_unavailable`, `control_unavailable`, `not_ready`). See the
[Rules guide](https://docs.brokersocket.com/rules),
[Rules API](https://docs.brokersocket.com/api/rules-api),
[locks](https://docs.brokersocket.com/api/rule-locks),
[Execution log](https://docs.brokersocket.com/api/rule-executions) and
[preset packs](https://docs.brokersocket.com/api/rule-presets).

## Webhooks

A webhook is a URL on your own HTTPS server that Brokersocket posts signed events to: a deal
filled, a request settled, an account disconnected, the kill switch engaged, a rule triggered or
locked, a TradingView alert refused. A workspace has at most 20. The API never answers a webhook's
signing secret, only `secret_hint`, its last four characters: the secret itself is in the dashboard.
`rotate_secret(webhook)` makes a new one, and the old one keeps signing for 24 hours.

```python
from brokersocket import Brokersocket

client = Brokersocket()

for webhook in client.webhooks.list()["webhooks"]:
    page = client.webhooks.deliveries(webhook["id"], status="failed", limit=10)
    print(webhook["name"], webhook["status"], len(page["deliveries"]), "failed deliveries")
```

`test(webhook)` sends a `webhook.test` event with one attempt and answers it; `test(webhook,
{"resume": True})` also makes a paused webhook active again when your server answers `2xx`.
`replay_delivery` sends a delivered or failed event again, as a new delivery with the same event
id, and `retry_delivery` makes a waiting delivery's next attempt now. Like the copier's, these
changes are sent once: read the delivery before you send one again. A refusal raises `NotFound`,
`InvalidRequest` (`invalid_request`: a bad URL, name, events or accounts), or `Conflict` with the
webhook's own `code`: `too_many_webhooks`, `endpoint_paused`, `not_retrying` or
`not_replayable`. Verify each delivery's signature on your server with a
[Standard Webhooks](https://www.standardwebhooks.com) library: see
[Verify the signature](https://docs.brokersocket.com/webhooks#verify-the-signature).

## Trade journal

The Trade journal rolls up deals from connected MT5, MT4 and cTrader accounts into round-trip
trades and keeps them permanently. Sandbox accounts are left out. The calls act for the key's
workspace, with a 40 s default attempt timeout.

- **Changes write only your review and notes.** `update_trade` and `update_day` never touch
  positions or orders at the broker. They are sent once and never retried: if one raises
  `APIConnectionError` or `Unavailable` (`control_unavailable`), read the trade or day back before
  sending it again. A field left out keeps its value, and a note is replaced whole.
- **Reads retry like account reads.** `trades`, `trade`, `stats`, `playbooks`, `tags` and `day`
  retry on transient failures and `429 rate_limited`. In `stats`, money totals are `None` when the
  matching trades use more than one currency: filter by `account` or `currency`.

```python
from brokersocket import Brokersocket

client = Brokersocket()

page = client.journal.trades(symbol="XAUUSD", per_page=10)
print(page["total"], "XAUUSD trades")

stats = client.journal.stats(symbol="XAUUSD")
print("net:", stats["totals"]["net"], stats["totals"]["currency"])

if page["trades"]:
    trade_id = page["trades"][0]["id"]
    reviewed = client.journal.update_trade(
        trade_id,
        {"grade": "A", "reviewed": True, "notes": {"takeaway": "Waited for the close."}},
    )
    print("reviewed:", reviewed["trade"]["id"], reviewed["trade"]["grade"])

day = client.journal.update_day(
    "2026-12-17",
    {"debrief": "Followed the London sweep plan."},
)
print("day:", day["day"]["date"])
```

Refusals raise `NotFound` (`not_found`), `InvalidRequest` (`invalid`, with each field's messages in
`body["errors"]` by path, or `payload_too_large`), `Conflict` (`conflict`) when editing a trade
whose account has Journal off, `RateLimited` (`rate_limited`) or `Unavailable` (`not_ready`,
`control_unavailable`). See the [Trade journal guide](https://docs.brokersocket.com/journal) for
risk, R, MAE/MFE, playbooks and sharing.

## Hosted EAs

Hosted EAs runs your own Expert Advisors on connected MT5 and MT4 accounts (not cTrader or the
sandbox), with a 95 s default attempt timeout like copiers and rules.

- **Changes, compiles and uploads are sent once and never retried.** Reads (`list`, `get`, `logs`,
  `data_files`, `read_data_file`) and `download_compiled` retry like account reads. After a
  `503 host_unavailable` or a lost answer (`APIConnectionError` or `503 control_unavailable`) on a
  change, read the account back first with `client.hosted_eas.get(account)` before trying again.
  `timeout` is per request (including each request inside `compile` and `upload_files`).
- **A chart only observes unless `allow_trading` is true.** New charts attached over the API start
  with trading off unless you pass `"allow_trading": True`, and terminal-wide AutoTrading must also
  be on for the EA to place orders.
- **Grants and download links are secrets.** Your API key is never sent to the compile, upload or
  download service: each service gets only its own grant, `download_compiled` sends no credential,
  and redirects are never followed. The SDK keeps grants and download links out of its errors and
  reprs, but httpx itself logs every request's URL (download links included) at `INFO` if you turn
  its logging on.

This compiles an MT5 EA from source, downloads the build, uploads and scans it, attaches it to a
chart in observe mode, and reads the current run's Experts log:

```python
from pathlib import Path

from brokersocket import Brokersocket

client = Brokersocket()
account_id = "acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f"

source = Path("TrendBot.mq5").read_bytes()
compiled = client.hosted_eas.compile(
    [{"name": "TrendBot.mq5", "content": source}],
    platform="mt5",
)
for diag in compiled["diagnostics"]:
    print(f"{diag['file']}:{diag['line']}:{diag['column']} {diag['severity']}: {diag['message']}")

if compiled["status"] != "compiled":
    raise SystemExit(f"Compile failed with {compiled['errors']} errors")

program = client.hosted_eas.download_compiled(compiled["download_url"])
uploaded = client.hosted_eas.upload_files(
    account_id,
    [{"name": compiled["file"], "kind": "expert", "content": program}],
)
attached = client.hosted_eas.attach(
    account_id,
    {
        "upload": uploaded["upload"],
        "file": uploaded["files"][0],
        # A chart only observes unless allow_trading is True.
        "charts": [{"symbol": "EURUSD", "timeframe": "H1", "allow_trading": False}],
    },
)
print("attached:", attached["file_id"])

tail = client.hosted_eas.logs(account_id, "experts", current_run=True)
for line in tail["lines"]:
    print(line["raw"])
```

To fix compiler errors in a loop without requesting a new grant each time, ask for one 15-minute
grant with `create_compile_url` and pass it to `compile`, then deploy the new build with `replace`
(keeping the EA's charts, inputs and trading switches):

```python
from pathlib import Path

from brokersocket import Brokersocket

client = Brokersocket()
account_id = "acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f"
file_id = "3f1c2d3e-4a5b-4c6d-8e7f-0a1b2c3d4e5f"

grant = client.hosted_eas.create_compile_url({"platform": "mt5"})
result = client.hosted_eas.compile(
    [{"name": "TrendBot.mq5", "content": Path("TrendBot.mq5").read_bytes()}],
    grant=grant,
)
if result["status"] == "compiled":
    program = client.hosted_eas.download_compiled(result["download_url"])
    uploaded = client.hosted_eas.upload_files(
        account_id,
        [{"name": result["file"], "kind": "expert", "content": program}],
    )
    replaced = client.hosted_eas.replace(
        account_id,
        file_id,
        {"upload": uploaded["upload"], "file": uploaded["files"][0]},
    )
    print("replaced:", replaced["ok"])
```

To write and read a plain-text file in the terminal's `MQL5/Files` (or `MQL4/Files`) folder, upload
it with `kind: "data_file"`, commit it with `path` added to the returned file reference, and read
its raw `bytes` back with `read_data_file`:

```python
from brokersocket import Brokersocket

client = Brokersocket()
account_id = "acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f"

uploaded = client.hosted_eas.upload_files(
    account_id,
    [{"name": "levels.csv", "kind": "data_file", "content": b"symbol,level\nEURUSD,1.0850\n"}],
)
client.hosted_eas.commit_data_file(
    account_id,
    {"upload": uploaded["upload"], "file": {**uploaded["files"][0], "path": "state/levels.csv"}},
)
raw = client.hosted_eas.read_data_file(account_id, "state/levels.csv")
print("data file bytes:", len(raw))
```

A `failed` compile is an answer (`status == "failed"`), not an error. Refusals raise:

- `PaymentRequired` (402 `payment_required`): Hosted EAs on the account are not paid for; nothing
  changed.
- `AuthenticationError` (`invalid_grant`, `expired_grant`): request a new grant.
- `RateLimited` (`rate_limited`, or `busy` on 429 or 503 from the compile or upload service).
- `InvalidRequest`: `invalid` (with `body["errors"]`), `payload_too_large`, and from the compile or
  upload service `entry_required` or `entry_not_found` (with candidate paths in `body["entries"]`),
  `malware`, `dll_import`, `bad_source`, `too_large`, `compile_timeout`, `file_mismatch`,
  `bad_name`, `not_a_program`, `not_text` or `bad_request`.
- `Conflict` (`conflict`), `NotFound` (`not_found`, including an expired download link), and
  `Unavailable` (`host_unavailable`, `control_unavailable`, `not_ready`, `compiler_unavailable`,
  `scanner_unavailable`).

See the [Hosted EAs guide](https://docs.brokersocket.com/hosted-eas) for billing, limits, charts,
WebRequest URLs and data files.

## Partner API

`BrokersocketPartners` and `AsyncBrokersocketPartners` call the Partner API at
`https://partners.brokersocket.com` with a partner provisioning key (`bsp_...`), read from `api_key`
or `BROKERSOCKET_PARTNER_KEY` (never `BROKERSOCKET_API_KEY`). Use `accounts` to connect and
manage MT5 and MT4 accounts, `brokers` (`servers`, `check_server`) to look up broker servers,
`webhooks` to manage partner endpoints and deliveries, and `capacity()` to read slot use.

```python
from brokersocket import BrokersocketPartners

partners = BrokersocketPartners()  # reads BROKERSOCKET_PARTNER_KEY
account = partners.accounts.create(
    {
        "platform": "mt5",
        "external_user_id": "usr_9481a",
        "external_account_id": "acct_4421",
        "label": "Primary Live",
        "credentials": {
            "type": "mt_password",
            "server": "Broker-Live",
            "login": "510293",
            "password": "the password your user gave you",
        },
    }
)
print("connecting:", account["account_id"], account["status"])
for item in partners.accounts.list(external_user_id="usr_9481a")["accounts"]:
    print(item["account_id"], item["platform"], item["status"])
```

Reads and `brokers.check_server` retry like other reads. `accounts.create` retries with the same
`Idempotency-Key` (a generated UUID when omitted) and raises `OutcomeUnknown` if an attempt may have
reached the server; every other change is sent once and never retried. See the
[Partner API docs](https://docs.brokersocket.com/partners) for endpoints and webhook events.

## Price streaming

`acct.prices.stream(symbols)` pushes an account's bid and ask for up to 50 symbols as the broker
sends them, over one WebSocket, so you don't poll `symbols.tick`. It works on MT5, MT4 and cTrader
accounts and on the sandbox, and carries prices and the account's connection to its broker, never
trades. Use it from your server: the key goes in the opening request's `Authorization` header,
never in the URL.

```python
from brokersocket import Brokersocket

client = Brokersocket()
acct = client.account("acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f")

with acct.prices.stream(["EURUSD", "XAUUSD"]) as stream:
    for event in stream:
        if event["type"] == "tick":
            print(event["symbol"], event["bid"], event["ask"], event["time_msc"])
        elif event["type"] == "connected":
            print("watching", event["subscribed"], "unknown", event["unknown"])
        elif event["type"] == "status":
            print("broker", "connected" if event["connected"] else event.get("reason"))
        elif event["type"] == "error":
            print("change refused:", event["code"], event["message"])
```

The stream opens when you start iterating, and yields each message as a dict with its `type`
(`ConnectedEvent`, `SubscribedEvent`, `TickEvent`, `StatusEvent` and `ErrorEvent` in
`brokersocket.prices`). `connected` comes first on every stream, `subscribed` after each change,
`status` when the account's connection to the broker changes (ticks stop until it is back), and
`error` when a change is refused: the stream stays open.

- **Changing the symbols:** `stream.subscribe(symbols)`, `stream.unsubscribe(symbols)` and
  `stream.set(symbols)` (`set([])` watches none and leaves the stream open). A name is 1 to 64
  bytes of UTF-8 with no commas, no ASCII control characters and no spaces at either end, and a
  stream or a change names at most 50: anything else raises `InvalidRequest` before anything is
  sent. A change made before the stream's `connected` message is sent with the whole set once it
  comes. A stream takes one change a second, with bursts of 4: past that the `error` is
  `rate_limited`.
- **Reconnecting:** a stream that drops is opened again, asking for the symbols you last set
  (`stream.symbols`): at once when the account moved host (close code 4010), and otherwise after
  0.5 s doubling to 30 s, with a random part, as after a restart (1001, 1012), a timeout (4008), a
  network drop or a `503` or `504`. Pass `reconnect=False` to get `APIConnectionError` (or
  `Unavailable` for a `503` or `504`) instead.
- **Ending:** `stream.close()`, leaving the `with` block, or a close with 1000 ends iteration
  (nothing more is yielded after `close()`).
  These raise, and never reconnect: `AuthenticationError` (`401`, or 4001 when the key is rolled
  or revoked), `NotFound` (`404`, or 4004 when the account is removed), `InvalidRequest` (`400`)
  and `RateLimited` (`429`: `too_many_streams` when the account has 5 open or the key 10).

`AsyncBrokersocket` streams the same way, with `async with` and `async for`, and awaits the
changes and `close()`:

```python
import asyncio

from brokersocket import AsyncBrokersocket


async def main() -> None:
    async with AsyncBrokersocket() as client:
        acct = client.account("acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f")
        async with acct.prices.stream(["EURUSD"]) as stream:
            ticks = 0
            async for event in stream:
                if event["type"] == "connected" and "GBPUSD" not in stream.symbols:
                    await stream.subscribe(["GBPUSD"])
                elif event["type"] == "tick":
                    print(event["symbol"], event["bid"], event["ask"])
                    ticks += 1
                    if ticks == 100:
                        break  # leaving the block closes the stream


asyncio.run(main())
```

Ticks come at most every 50 ms for a symbol: when prices move faster, the latest is sent and those
in between skipped. See [Price streaming](https://docs.brokersocket.com/price-streaming) for every
message, close code and limit.

## Sync and async

`Brokersocket` is synchronous; `AsyncBrokersocket` has the same calls, awaited.

```python
import asyncio

from brokersocket import AsyncBrokersocket


async def main() -> None:
    async with AsyncBrokersocket() as client:
        acct = client.account("acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f")
        account, positions = await asyncio.gather(acct.get(), acct.positions.list())
        print(account["equity"], len(positions))


asyncio.run(main())
```

Keep the key on your server: the API doesn't answer browsers, and the key is never logged or put
in an error message by this SDK.

## Links

- Docs: [Quickstart](https://docs.brokersocket.com/quickstart),
  [API reference](https://docs.brokersocket.com/api/place-an-order),
  [Errors and retcodes](https://docs.brokersocket.com/errors),
  [Rate limits](https://docs.brokersocket.com/rate-limits)
- Guides: [MT4 accounts](https://docs.brokersocket.com/mt4),
  [cTrader accounts](https://docs.brokersocket.com/ctrader),
  [Trade copier](https://docs.brokersocket.com/trade-copier),
  [Webhooks](https://docs.brokersocket.com/webhooks),
  [Rules](https://docs.brokersocket.com/rules),
  [Execution log](https://docs.brokersocket.com/api/rule-executions),
  [Preset packs](https://docs.brokersocket.com/api/rule-presets),
  [Trade journal](https://docs.brokersocket.com/journal),
  [Hosted EAs](https://docs.brokersocket.com/hosted-eas),
  [Price streaming](https://docs.brokersocket.com/price-streaming)
- [MCP server](https://docs.brokersocket.com/mcp) for AI apps
- [Changelog](CHANGELOG.md)

## Versioning and support

Versions follow semver and are 0.x for now: until 1.0, a minor release (0.2, 0.3) may change
the API of this SDK, and the changelog says how. Report bugs in this SDK on
[GitHub issues](https://github.com/brokersocket/brokersocket-python/issues). Questions about your account
or billing go to [support@brokersocket.com](mailto:support@brokersocket.com).

## License

MIT. See [LICENSE](LICENSE).

MetaTrader is a trademark of MetaQuotes Ltd. Brokersocket is not affiliated with MetaQuotes.
