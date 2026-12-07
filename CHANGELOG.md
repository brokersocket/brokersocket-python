# Changelog

Each release names the API document snapshot it was built from (`openapi.json`, with the
fingerprint `python scripts/spec_diff.py --fingerprint openapi.json` prints).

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
