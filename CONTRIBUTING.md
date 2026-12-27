# Contributing

Bug reports and pull requests for this SDK are welcome. Questions about your account, billing or
a trade go to [hello@brokersocket.com](mailto:hello@brokersocket.com).

## Setup

You need [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest
```

Before a pull request, run the checks CI runs:

```bash
uv run ruff check
uv run ruff format --check
uv run pyright
uv run python scripts/generate.py --check
uv run pytest
```

## How the SDK is laid out

- `openapi.json` is a snapshot of the published document, `https://docs.brokersocket.com/openapi.json`.
- `scripts/generate.py` writes `src/brokersocket/_generated/` (types and tables) and
  `tests/fixtures/spec/` (the document's response examples) from it. Never edit those by hand:
  change the snapshot and run the script.
- `src/brokersocket/_core.py` decides what a call returns, raises and retries, without any I/O.
  `client.py` and `aio.py` are thin sync and async shells over it.
- `conformance/` holds language-neutral cases that this SDK and the TypeScript SDK both run. Change
  them only together with the other SDK.

## Rules that matter here

- A retry never changes the `Idempotency-Key`, the method, the URL or the body.
- A Trade copier, webhook, rules, journal or hosted EA change (any of their calls but a read;
  `rules.preview` is a POST read) is sent once and never repeated: it carries no idempotency key,
  so a repeat could make the change twice. The same goes for a compile and an upload.
- The API key goes to the API only. The compile and upload services get the grant made for them,
  and a compiled program's download gets no credential.
- Field names stay exactly as the API sends them (`type_filling`, `position_by`).

## Tests

Tests never talk to Brokersocket: they use fake transports, a fake clock and local fake servers. Don't
add a real API key, account or anything from one to this repository.

## Changelog

Add a line to `CHANGELOG.md` under the next version in the same pull request (Added, Changed,
Fixed, Spec).
