# Changelog

Each release names the API document snapshot it was built from (`openapi.json`, with the
fingerprint `python scripts/spec_diff.py --fingerprint openapi.json` prints).

## 0.9.1 (Dec 29, 2026)

Built from the API document snapshot, fingerprint `e6118b3fe690`. No call, type name or field
changed. Every 0.9.0 call works as before.

### Changed

- Engaging an account's kill switch now blocks new orders first, then stops its Hosted EAs, then
  cancels pending orders and closes positions. `503 hosted_ea_not_stopped` now means the switch
  is engaged and blocks new orders, but the Hosted EAs couldn't be stopped: they may still
  trade, and nothing was canceled or closed. The answer's `kill_switch` view is in
  `error.body["kill_switch"]`; engage it again shortly.
- `403 read_only` now also covers a cTrader account connected with read-only access: connect its
  cTrader ID again with trading access.
- A ticket in the path that isn't a whole number now answers 400 `invalid_request` with a JSON
  body, raising `InvalidRequest`; an empty 400 body is still handled the same way.
- `feed` on the copier's live Master (`CopierMasterLive`) is marked deprecated in the document.
- US English in the documentation and docstrings.

### Spec

- Synced `openapi.json` with the published document. Still 92 operations.

## 0.9.0 (Dec 28, 2026)

Built from the API document snapshot, fingerprint `b20feab1aae8`, which adds the `read_only`
refusal. Adds the Partner API clients (`BrokersocketPartners` and `AsyncBrokersocketPartners`) for
connecting and managing MT5 and MT4 accounts, looking up broker servers, reading capacity and
managing partner webhooks. Every 0.8.0 call works as before.

### Added

- `BrokersocketPartners` and `AsyncBrokersocketPartners` for `https://partners.brokersocket.com`,
  reading `api_key` or `BROKERSOCKET_PARTNER_KEY` (never `BROKERSOCKET_API_KEY`).
- `accounts` (`create`, `list`, `get`, `update`, `update_credentials`, `start`, `stop`, `restart`,
  `delete`), `brokers` (`servers`, `check_server` for `"mt5"` and `"mt4"`), `capacity()`, and
  `webhooks` (`list`, `create`, `get`, `update`, `delete`, `rotate`, `pause`, `resume`, `test`,
  `deliveries`, `delivery`, `replay`).
- Partner retry rules and error mappings to the existing exceptions. Reads and `check_server` retry
  like other reads; `accounts.create` retries with the same `Idempotency-Key` (a generated UUID when
  omitted) and raises `OutcomeUnknown` if an attempt may have reached the server. Every other change
  is sent once, and `login_throttled`, `replay_limit` and `environment_full` are never retried.
- `Partner...` types for accounts, broker servers, capacity, webhooks, deliveries and the typed
  `PartnerEvent` envelope, in `brokersocket.types`.
- `ReadOnlyAccount` for `403 read_only`, raised by trade calls, `close_all` and engaging the kill
  switch when the account is logged in with its investor (read-only) password. Nothing was sent,
  and it is never retried: change the account's password to its trading (master) password to trade.
  If an earlier attempt may have been sent, the call ends as `OutcomeUnknown` with
  `ReadOnlyAccount` as its cause. A request already recorded when the login turned out to be
  read-only is returned as a `not_sent` request, as before.
- `read_only` on `AccountView`: whether the account is logged in with an investor password, or
  `None` until its login is known.

### Changed

- Editing a Journal trade while Journal is off for its account answers `409 conflict`, which
  raises `Conflict`.

### Spec

- Synced `openapi.json` with the published document, which adds the `read_only` refusal and the
  Journal `409 conflict`. Still 92 operations.

## 0.8.0 (Dec 27, 2026)

Built from the API document snapshot, fingerprint `13c636ce307e`, which adds the Trade journal and
Hosted EAs. Every 0.7.0 call works as before.

### Added

- `client.journal`, on `Brokersocket` and `AsyncBrokersocket`, covering all 8 operations under
  `/v1/journal`: `trades`, `trade`, `update_trade`, `stats`, `playbooks`, `tags`, `day` and
  `update_day`. Reads retry like account reads; `update_trade` and `update_day` are sent once and
  never repeated. Calls use the normal 40 s default attempt timeout.
- `client.hosted_eas`, on `Brokersocket` and `AsyncBrokersocket`, covering all 19 operations under
  `/v1/ea`: `list`, `get`, `logs`, `create_compile_url`, `create_upload_url`, `attach`, `replace`,
  `rollback`, `update_urls`, `delete`, `attach_chart`, `update_chart`, `delete_chart`,
  `update_auto_trading`, `control`, `data_files`, `commit_data_file`, `read_data_file` and
  `delete_data_file`. `read_data_file` returns raw `bytes`. Calls have the copier and rules calls'
  95 s default attempt timeout.
- Three helpers on `client.hosted_eas` (sync and async): `upload_files` (hashes files, requests
  upload grants and uploads each file in order), `compile` (compiles MQL5 or MQL4 source with a
  `platform` or a reusable `grant` from `create_compile_url`, returning an `EaCompileResult`
  whether `status` is `"compiled"` or `"failed"`), and `download_compiled` (downloads the compiled
  program's raw `bytes` with no credential). Your API key is never sent to the compile, upload or
  download services; each service gets only its own grant, `download_compiled` sends none, and
  redirects are never followed.
- `PaymentRequired` for `402 payment_required`, raised on a Hosted EA change for an account whose
  Hosted EAs are not paid for. Nothing was changed. Distinct from `BillingHold` (423).
- Error mappings for the compile and upload services: `AuthenticationError` (`invalid_grant`,
  `expired_grant`), `RateLimited` (`busy` on 429 or 503, with `retry_after`), `Unavailable`
  (`compiler_unavailable`, `scanner_unavailable`), `NotFound` (`not_found` for an expired download
  link), and `InvalidRequest` (`bad_request`, `too_large`, `bad_source`, `entry_required`,
  `entry_not_found`, `compile_timeout`, `file_mismatch`, `bad_name`, `not_a_program`,
  `dll_import`, `not_text`, `malware`). `entry_required` and `entry_not_found` carry `entries` on
  `error.body`.
- Types for the Journal and Hosted EA schemas in `brokersocket.types`, plus the hand-written helper
  types: `EaFileToUpload`, `EaUploaded`, `EaFileScan`, `EaSourceFile`, `EaSourceAnalysis`,
  `EaSourceInput`, `EaSourceInputOption`, `EaDiagnostic`, `EaPreflightWarning`, `EaCompiled`,
  `EaCompileFailed` and `EaCompileResult`.

### Changed

- Retry policy: Journal and Hosted EA reads, and `download_compiled`, retry like account reads;
  Journal and Hosted EA changes, grant requests, compiles and uploads are sent once and never
  retried.

### Spec

- 92 operations, up from 65: 8 under `/v1/journal` and 19 under `/v1/ea`.

## 0.7.0 (Dec 23, 2026)

Built from the API document snapshot, fingerprint `8a182118e9b1`, which adds Rules and removes the
Trade copier's daily drawdown limit.

### Removed

- Breaking: the Trade copier's daily drawdown limit. `daily_drawdown_pct` is removed from
  `FollowerSettings` and `FollowerSettingsInput`; `daily_drawdown_pct` and
  `daily_drawdown_limit_pct` from `CopierFollowerLive`; and `worst_daily_drawdown_pct` from
  `CopierScorecard`. To migrate, set a `daily_loss` or `max_drawdown` account rule with
  `client.rules`. `equity_protector` stays in the enums for older history.

### Added

- `client.rules`, on `Brokersocket` and `AsyncBrokersocket`, covering all 13 operations under
  `/v1/rules`: `list`, `create`, `preview`, `status`, `get`, `update`, `delete`, `lift_lock`,
  `presets`, `apply_preset`, `clone`, `executions` and `execution`. Reads and `preview` (a POST that
  stores nothing) are retried; changes are sent once. `lift_lock` takes `{"confirm": True}`, which
  the SDK never fills in. Calls have the copier calls' 95 s default attempt timeout.
- `RuleBlocked` for `423 rule_blocked`, raised when an order would cross a rule's limit on the
  account. Never retried: nothing was sent. If an earlier attempt may have been sent, the call ends
  as `OutcomeUnknown` with `RuleBlocked` as its cause. Closing positions, canceling orders and
  setting stops still work.
- Types for the Rules schemas in `brokersocket.types`, with `RuleRefusal` and `KillSwitchLockView`,
  plus `locks` and `message` on `KillSwitchView`, `swap` on `CopierPosition` and `connected` on
  `CopierFollowerLive`.
- Webhook event types `rule.triggered`, `rule.warning`, `rule.locked`, `rule.unlocked` and
  `rule.attention`, and patterns `rules.*` and `rule.*`.

### Changed

- Lifting an account's kill switch removes only the manual lock: when a rule holds the switch too,
  the answer still has `engaged: True`, with the rules in `locks` and a `message` naming them.
- `resume` on a Follower now resumes one paused by `conflict` or `spec_drift`.
- Rules refusals raise the existing `NotFound`, `InvalidRequest`, `Conflict` and `Unavailable`.

### Spec

- 65 operations, up from 52: the 13 under `/v1/rules`.

## 0.6.1 (Dec 22, 2026)

Built from the API document snapshot, fingerprint `fb2652227b60`. No API or behavior changes from
`0.6.0`.

### Spec

- Synced `openapi.json` with the published document, which rewords the description of `feed` on
  `CopierMasterLive`.

## 0.6.0 (Dec 22, 2026)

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

## 0.5.0 (Dec 17, 2026)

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

## 0.4.0 (Dec 13, 2026)

Built from the API document snapshot, fingerprint `4ff6b2e8aa5f`: what a close realized, an
opt-in flatten for close-all, and a filling mode MT5 picks from the symbol. Every 0.3.1 call works
as before, with the same defaults.

### Added

- `TradeRequest.realised`: what a request realized from the broker's closing deals, typed as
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

## 0.3.1 (Dec 13, 2026)

Built from the API document snapshot, fingerprint `b1b6fa968788`, which adds two Trade copier
response fields. No method changes from `0.3.0`.

### Added

- `failed` on `CopierLast24h` (copies that failed), and `open_copies` on `CopierFollowerLive`
  (copies its host holds open, or `None` while unknown).
- README links to the website, interactive API demo, SDK documentation and free MT5 sandbox.

## 0.3.0 (Dec 12, 2026)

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

## 0.1.1 (Dec 7, 2026)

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
