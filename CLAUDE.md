# reya-python-sdk — Python SDK

## Commands
```bash
make install                # Install dependencies with the dev extra (pytest, linters)
make test                   # Offline test suite
poetry run pytest tests/validation/test_client_guards.py    # One test file
make lint                   # All linters and formatters, mypy included, via pre-commit
make pre-commit hook=black  # One of them
```

A plain `poetry install` leaves out the dev extra, so pytest and the linters are missing.

## Generated code
`sdk/open_api/`, `sdk/async_api/` and `sdk/async_exec_api/` are generated from the `specs/` submodule by
`scripts/generate-api.sh` and `scripts/generate-ws.sh`. Don't edit them by hand. The clients to change are
`sdk/reya_rest_api/`, `sdk/reya_websocket/`, `sdk/reya_ws_exec/` and `sdk/reya_rpc/`.

## Tests
* `tests/` holds offline unit tests only (no network, no `.env`): `tests/parity/` (EIP-712 golden vectors and wire serialization), `tests/validation/` (client guards, generated models, WebSocket parsing, examples), `tests/rpc/`.
* `pin_offline_clock` in `tests/conftest.py` freezes the client clock for `offline`-marked tests; see `tests/offline_clock.py`.
* Live end-to-end suites are not kept in this repo.

## Networks
- Mainnet: chain_id=1729
- Testnet (devnet1): chain_id=89346162. Take the URLs and `REYA_ORDERS_GATEWAY` (the EIP-712 verifying contract) from the
  devnet1 block of `.env.example`: they must match.
- `sdk/reya_rpc` (on-chain actions) and `examples/rpc` support mainnet only; contract addresses in `sdk/reya_rpc/config.py`

## Running examples
Copy `.env.example` to `.env` and fill in the accounts you need, then:
```bash
poetry run python -m examples.rest_api.perps.wallet_example
poetry run python -m examples.websocket.perps.market_monitoring
poetry run python -m examples.rpc.ma_funds_flow    # mainnet only
```

## Versioning
The version is `X.Y.Z.W`: `X.Y.Z` is the API specs tag and `W` is the SDK build number. Every PR needs a bump, and the generated
client carries the version. So in each PR raise `version` in `pyproject.toml` by one build number (or to `X.Y.Z.0` for a new specs
tag), then run `scripts/generate-api.sh` and commit the result. If you leave the version alone, CI commits the bump by itself and
then fails, because the client was not regenerated.
