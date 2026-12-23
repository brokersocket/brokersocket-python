# Changelog

Each release names the API document snapshot it was built from (`openapi.json`, with the
fingerprint `python scripts/spec_diff.py --fingerprint openapi.json` prints).

## 0.7.0 (23 Dec 2026)

Built from the API document snapshot, fingerprint `8a182118e9b1`, which adds automation rules and
removes the Trade copier's daily drawdown limit. It covers all 65 operations: 21 account calls,
18 Trade copier calls, 13 webhook calls and 13 rules calls, on `Brokersocket` and
`AsyncBrokersocket` alike.

### Removed

- Breaking: the Trade copier's daily drawdown limit. `daily_drawdown_pct` is removed from
  `FollowerSettings` and `FollowerSettingsInput`; `daily_drawdown_pct` and
  `daily_drawdown_limit_pct` from `CopierFollowerLive`; and `worst_daily_drawdown_pct` from
  `CopierScorecard`. Migration: set an account rule such as `daily_loss` or `max_drawdown` on the
  account with `client.rules.create` instead. `equity_protector` stays in the enums for older
  history.

### Added

- `client.rules` and `AsyncBrokersocket.rules`, with all 13 Rules calls: `list`, `create`,
  `preview`, `status`, `get`, `update`, `delete`, `lift_lock`, `presets`, `apply_preset`, `clone`,
  `executions` and `execution`. `preview` is a POST that stores nothing, with a body, and retries
  like the reads. `create`, `update`, `delete`, `lift_lock`, `apply_preset` and `clone` are sent
  once and never repeated. Every rules call has the 95 s default attempt timeout.
- `RuleBlocked` (`rule_blocked`, 423), exported: an automation rule on the account limits how much
  it may take on and this order would go past it. Never retried; closing positions, cancelling
  orders and setting stops still work.
- Types for every new Rules schema in `brokersocket.types`, including `RuleRefusal` and
  `KillSwitchLockView`, and the query types for the three filtered reads.
- Trade copier fields `swap` on `CopierPosition` and `connected` on `CopierFollowerLive`.
- Webhook event types `rule.triggered`, `rule.warning`, `rule.locked`, `rule.unlocked` and
  `rule.attention`, and patterns `rules.*` and `rule.*`.
- README sections "Rules" and its call table, covering `monitor_only`, `preview`, single-send
  changes, `lift_lock` confirmation and `RuleBlocked`.

### Changed

- `KillSwitchView` has `locks` (what holds the switch) and an optional `message`. Lifting an
  account's kill switch takes off only the manual lock: when a rule also holds it, the answer still
  has `engaged: true` and `message` names the rule. The docs on `kill_switch.lift` and
  `KillSwitchEngaged` say so.
- `change_follower` with `resume: True` resumes a Follower paused by `conflict` or `spec_drift`.
- Rules calls' refusals raise the existing `NotFound`, `InvalidRequest`, `Conflict` and
  `Unavailable` classes; their docs include rules.
- README counts, error list, retry and timeout paragraphs, webhook events and scorecard wording
  updated for rules and the removed drawdown limit.

### Spec

- 65 operations: 13 added under `/v1/rules`, and the daily drawdown fields removed from the Trade
  copier schemas.

## 0.6.1 (22 Dec 2026)

Built from the API document snapshot, fingerprint `fb2652227b60`. No API or behavior changes from
`0.6.0`.

### Spec

- Synced `openapi.json` with the published document, which rewords the description of `feed` on
  `CopierMasterLive`.

## 0.6.0 (22 Dec 2026)

Built from the API document snapshot, fingerprint `865f349692d2`, which removes the sandbox
copier. Its methods and types are gone from the SDK too. Engaging the kill switch on an account
with Hosted EAs has its own failure.

### Removed

- Breaking: `client.copiers.launch_sandbox` and `client.copiers.sandbox_test`, and the types
  `SandboxCopierLaunch`, `CopierSandboxTest` and `CopierSandboxTestResult`. The API no longer has
  a sandbox copier, and the workspace's sandbox account can't be a Master or a Follower: use
  broker demo accounts to try a copier. The sandbox account itself still works on every account
  call.
- Breaking: `is_sandbox` from `Copier` and `CopierSummary`, `sandbox_role` from `CopierAccount`,
  and `listed` from `CopierSymbolMapping`'s `source`. The API no longer sends them, and
  `CopierAccount`'s `sandbox` is always False.

### Added

- The `hosted_ea_not_stopped` error code (503), from engaging an account's kill switch when its
  Hosted EAs couldn't be stopped first. It is retried, then raises `Unavailable`, not
  `AccountUnavailable`: the switch is not engaged, nothing was blocked, deleted or closed, and
  the EAs may still be trading. Engage it again shortly.

### Spec

- 52 operations, without `POST /v1/copiers/sandbox` and `POST /v1/copiers/{copier}/sandbox-tests`.
  Removing a Follower no longer answers `409`.

## 0.5.0 (17 Dec 2026)

Built from the API document snapshot, fingerprint `c6aa26279af0`, which adds Trade copier
Follower settings (the price stream is a WebSocket, not in the document). Live prices over one
WebSocket per account. Every 0.4.0 call works as before.

### Added

- `account(id).prices.stream(symbols=(), *, reconnect=True)`: an account's bid and ask for up to
  50 symbols, pushed as the broker sends them. Use it with `with` and iterate it on
  `Brokersocket`, or `async with` and `async for` on `AsyncBrokersocket` (the call itself is not
  awaited). It opens on the first iteration, with the key in the `Authorization` header only.
- Each message is a dict with the stream's own fields, typed in the new `brokersocket.prices`:
  `ConnectedEvent`, `SubscribedEvent`, `TickEvent`, `StatusEvent` and `ErrorEvent`, together
  `PriceEvent`. A refused change is yielded as an `error` message, and the stream stays open.
- `subscribe(symbols)`, `unsubscribe(symbols)` and `set(symbols)` (`set([])` watches none) change
  an open stream, and `close()` ends it; on the async stream they are awaited. `symbols` is the
  set asked for. A name of 1 to 64 bytes of UTF-8 with no commas, ASCII control characters or
  spaces at either end, and at most 50 in a stream or a change (an `unsubscribe` too), are
  checked before anything is sent: `InvalidRequest` otherwise.
- Reconnecting: a stream that drops opens again with the set last asked for, at once when the
  account moved host (4010), and otherwise after 0.5 s doubling to 30 s with a random part
  (1001, 1006, 1012, 4008, a network failure, or a `503` or `504` refusal), the waits starting
  over after a stream that stayed open 30 s. A set too long for the query, or changed while the
  stream opens, is sent as one `set` once its `connected` message comes. `reconnect=False` raises
  `APIConnectionError`, or `Unavailable` for a `503` or `504`, instead.
- A close with 1000 ends iteration. These raise and never reconnect: `AuthenticationError`
  (`401`, close 4001), `NotFound` (`404`, close 4004), `InvalidRequest` (`400`, close 1009) and
  `RateLimited` (`429` `rate_limited` or `too_many_streams`). A close's error has the close code
  as its `status`.
- README section "Price streaming", with a sync and an async example.
- Trade copier Follower settings `copy_sl` and `copy_tp` (whether a stop loss or take profit is
  copied, default `True`) and `sl_buffer` (widens the copied stop loss, `None` when off), on
  `FollowerSettings` and `FollowerSettingsInput`. `max_price_distance` is now nullable: `None`
  turns the price guard off, and a new Follower starts with it off instead of 5 pips.

### Changed

- New dependency: `websockets>=14,<17`. The stream never follows a redirect, and websockets'
  DEBUG lines, which list the opening request's headers, are left out of its log.

## 0.4.0 (13 Dec 2026)

Built from the API document snapshot, fingerprint `4ff6b2e8aa5f`: what a close realised, an
opt-in flatten for close-all, and a filling mode MT5 picks from the symbol. Every 0.3.1 call works
as before, with the same defaults.

### Added

- `TradeRequest.realised`: what a request realised from the broker's closing deals, typed as
  `Realised` (`RealisedKnown` or `RealisedAwaited`). `status` "known" carries `profit`,
  `commission`, `swap`, `fee`, `currency` and `deals`; "pending" and "unknown" carry only the
  `deals` known so far, never 0 in place of amounts. `None` when the request closed nothing.
  Closes, close by, netting orders that reduce or reverse a position, lookups, and the requests in
  a close-all's and the kill switch's `closed` carry it.
- `cancel_pending` on `positions.close_all`: True cancels every pending order, closes every
  position open after that and reads the account again. The outcome adds `cancellations`,
  `cancel_failed` (`CancelRefused`) and `orders_remaining`, and `flat` then means no position, no
  pending order and no trade without a known outcome. Left out, pending orders are left alone as
  before. The same idempotency key retries only what never reached the broker; a new key reads
  the account again.
- `filling_unavailable` (422) raises `InvalidRequest`, never retried: an MT5 order, check or close
  left `type_filling` out and the symbol left no mode to pick. Nothing was sent. A close may also
  raise `NotFound` (`no_such_symbol`), with nothing sent.
- Types `Realised`, `RealisedKnown`, `RealisedAwaited` and `CancelRefused` in
  `brokersocket.types`.

### Changed

- `type_filling` is optional on MT5 for `orders.place`, `orders.check` and `positions.close`
  (all or part of a position): left out, a pending order sends "return", and a market order or
  close "fok" if the symbol allows it, else "ioc", else what its execution mode takes.
  `sent["type_filling"]` reports the mode used, and a mode you give is sent as it is. MT4 and
  cTrader are unchanged. `positions.close_all` and the kill switch pick each close's mode the
  same way, but never refuse for it: where the symbol leaves no mode, the close goes with
  "return".
- An order placed or a position closed without `type_filling` that meets 503 `terminal_error`
  or 504 `terminal_timeout` (the terminal failed a read before recording anything) is retried
  with the same key (`terminal_error` once more), then raises `TerminalError` or
  `TerminalTimeout`: nothing was sent. With a mode given no symbol is read, so an order's
  `terminal_error` and `terminal_timeout` and a close's `terminal_error` still end in
  `OutcomeUnknown`. A close reads its position whatever the mode, so its `terminal_timeout` is
  retried and raised as before. An answer lost earlier in the call still ends in
  `OutcomeUnknown`.
- The README quickstart and journal leave `type_filling` out of orders and closes on every
  platform. New sections cover `realised` and `cancel_pending`, with when to use the same
  idempotency key and when a new one.

### Spec

- Built from the API document snapshot, fingerprint `4ff6b2e8aa5f`: `realised` on `RequestView`,
  the `Realised`, `RealisedKnown`, `RealisedAwaited` and `CancelRefused` schemas,
  `cancel_pending` on `CloseAllPositions`, `cancellations`, `cancel_failed` and
  `orders_remaining` on `CloseAllOutcome`, `type_filling` optional on MT5 orders, and the
  `filling_unavailable` code (422 on placing and checking an order, beside 404
  `no_such_symbol`). Closing a position: `type_filling` optional on MT5, with 422
  `filling_unavailable`, 404 `no_such_symbol` and 503 `terminal_error`. Close-all and the kill
  switch: on MT5 a close whose symbol leaves no mode goes with "return".

## 0.3.1 (13 Dec 2026)

Built from the API document snapshot, fingerprint `b1b6fa968788`, which adds two Trade copier
response fields. No method changes from `0.3.0`.

### Added

- `failed` on `CopierLast24h` (copies that failed), and `open_copies` on `CopierFollowerLive`
  (copies its host holds open, or `None` while unknown).
- README links to the website, interactive API demo, SDK documentation and free MT5 sandbox.

## 0.3.0 (12 Dec 2026)

cTrader accounts, the Trade copier and webhooks. The SDK now covers all 54 operations of the API
document: 21 account calls, 20 Trade copier calls and 13 webhook calls, on `Brokersocket` and
`AsyncBrokersocket` alike.

### Added

- `client.copiers`, the workspace's Trade copier: `list`, `get`, `create`, `update`, `delete`,
  `preview`, `launch_sandbox`, `engage_kill_switch`, `lift_kill_switch`, `add_follower`,
  `change_follower`, `remove_follower`, `follower_symbols`, `put_follower_symbols`,
  `rescan_follower_symbols`, `status`, `sandbox_test`, `traces`, `trace` and `scorecard`. Ids are
  positional, bodies are typed dicts, and query parameters are keyword arguments (left out when
  None). Answers are the API's JSON as it is: `list()` answers a `CopierList`
  (`{"copiers": [...]}`), and `traces` a page with `next`.
- `client.webhooks`, the workspace's outbound webhooks: `list`, `get`, `create`, `update`,
  `delete`, `rotate_secret`, `pause`, `resume`, `test`, `deliveries`, `delivery`,
  `replay_delivery` and `retry_delivery`. `list()` answers a `WebhookList`
  (`{"webhooks": [...]}`), and `deliveries` a page with `next`. No answer carries a signing
  secret, only `secret_hint`.
- cTrader accounts: `platform` can be `"ctrader"`, and the 422 code `not_supported_on_ctrader`
  raises `InvalidRequest`, never retried: nothing was sent. Types for a trade result's
  `ctrader_error`, `ctrader_error_text`, `sl` and `tp`.
- `RateLimited`, for `429 rate_limited` from the gateway or an account's read limits, with
  `retry_after` in seconds. Nothing was sent.
- `Conflict`, for a copier or webhook call's 409 (`conflict`, `too_many_webhooks`,
  `endpoint_paused`, `not_retrying`, `not_replayable`): nothing was changed. The other copier and
  webhook refusals: `not_found` raises `NotFound`, `invalid` and `payload_too_large` raise
  `InvalidRequest` (a copier's `invalid` lists each field in `body["errors"]`), and the 503s
  (`not_ready`, `host_unavailable`, `control_unavailable`) raise `Unavailable`, on a read or a
  change.

### Changed

- `rate_limited` with a `Retry-After` is tried again on every account call (reads, order checks,
  the kill switch and trade calls) and on copier and webhook reads, waiting what `Retry-After`
  says; without one it raises `RateLimited` at once. A copier or webhook change is never tried
  again.
- A copier or webhook change (every call but their reads) is sent once and never repeated, and
  takes `timeout` but no `max_retries`: it carries no idempotency key, so if it raises
  `APIConnectionError` or `Unavailable` 503 `control_unavailable`, the change may have been made.
  Their reads retry like the account reads.
- A copier call's attempt may take 95 seconds by default (the gateway gives it up to 90), where
  other calls keep 40. A `timeout` you set, on the client or the call, replaces both defaults.
- The README covers cTrader, lists every call, and adds Trade copier and webhook sections with
  examples that use only the sandbox copier and reads. Its quickstart and journal leave
  `type_filling` out on cTrader as on MT4. The quickstart runs only on a demo hedging account,
  and closes only the position its order opened: the one whose ticket is the result's `position`
  (on MT5 and MT4, the order's ticket when the result gives none).

### Fixed

- The README examples use the account id format the API has (`acc_` and 32 hex characters).

### Spec

- Built from the API document snapshot, fingerprint `3c696bce0c49`: the Trade copier
  (`/v1/copiers`) and webhook (`/v1/webhooks`) operations, cTrader accounts (`ctrader` in
  `Platform`, and `x-platform-note` on the fields where cTrader differs), the
  `not_supported_on_ctrader` and `rate_limited` codes, and `429` on every account call.

## 0.2.0

MT4 accounts. Brokersocket hosts MT4 accounts as well as MT5 ones, behind the same calls.

### Added

- `InvalidRequest` for the new 422 code `not_supported_on_mt4`: the account is MT4 and the call
  needs MT5 (`orders.check`, a stop-limit order or price, or `type_time` "day" or
  "specified_day"). It is never retried, on any kind of call.
- Types for the MT4 fields: `platform` on the account (`"mt5"` or `"mt4"`, the new `Platform`
  type), `mt4_error`, `mt4_error_text` and `remainder_ticket` on a trade result, and
  `trade_allowed`, `swap_long` and `swap_short` on a symbol.
- A README section on where MT4 differs from MT5.

### Changed

- `type_filling` is optional on `orders.place`, `orders.check` and `positions.close`, and left
  out of the request when it is None. MT5 accounts still need it; MT4 accounts ignore it. Calls
  that pass it work as before.
- The README's quickstart and journal examples work on MT4 accounts: they pick a filling mode
  only when the account's `platform` is `"mt5"`.
- Package description and keywords name MT4.

### Spec

- Built from the API document snapshot, fingerprint `02c8e84aa5b9`. The `magic_reserved`,
  `trade_rejected`, `not_executed` and `bad_command` descriptions now cover MT4.

## 0.1.1 (7 Dec 2026)

- Added MetaTrader 5 / MT5 search keywords and updated package metadata and support contact. No code or API changes from `0.1.0`.

## 0.1.0

The first release.

### Added

- `Brokersocket` (sync) and `AsyncBrokersocket` (async), with `api_key` (default
  `BROKERSOCKET_API_KEY`), `base_url`, `timeout` (40 s per attempt), `max_retries` (2) and
  `retry_deadline` (60 s).
- The read calls on `client.account(id)`: `get`, `positions.list`, `orders.list`, `requests.get`,
  `history.deals`, `history.orders`, `symbols.list`, `symbols.get`, `symbols.tick`,
  `symbols.bars` and `kill_switch.get`.
- `symbols.bars(symbol, timeframe=..., count=..., from_=..., to=...)`: price bars from the
  terminal's history, oldest first.
- The trade calls: `orders.place`, `orders.modify`, `orders.cancel`, `positions.close`,
  `positions.close_by` and `positions.set_levels`. Each returns the recorded request as a
  `TradeRequest` whatever its state, sends one idempotency key on every attempt, and raises
  `OutcomeUnknown` (with the key) when the trade may have reached the host and no answer came back.
- `positions.close_all(...)`: closes every open position that matches the filters, with each
  close recorded under the idempotency key and the position's ticket. Its failures follow the
  trade rules: `OutcomeUnknown` carries the key when the call may have reached the host, and
  calling again with that key never sends a second close for a position.
- `idempotency_key=` on the trade calls, checked before sending, and `brokersocket.new_key()`.
- `orders.check`, `kill_switch.engage` and `kill_switch.lift`.
- `requests.wait(id, timeout=30)`: looks a request up until it is final or the time is up.
- `TradeRequest`, the type a recorded request comes back as from a trade call or a lookup.
- An exception for every error code the API answers with, and retries for the answers worth
  repeating.
- Types for every answer, generated from the API's OpenAPI document (`brokersocket.types`).
- Dependency: `httpx`.

### Spec

- Built from the API document snapshot, fingerprint `ce4d7f83ef5c`.
