# Changelog

All notable changes to the Reya Python SDK are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- `examples/strategies/chase_limit_order.py`: a post-only limit order that follows the best price on its own
  side with `modify_order`, at most every five seconds and never past a maximum distance.
- TWAP orders, on REST and ws-exec: `create_twap_order(TwapOrderParameters(...))`
  trades `qty` in slices, one every `interval_secs` for `duration_secs`, and never
  at a price worse than `limit_px`. It is one signed order: `openOrders` and
  `orderChanges` show its `twap` schedule and how much it has traded, and it ends
  `FILLED` or `CANCELLED`, with the new reason `TWAP_SHORTFALL` if something is
  left after its last slice. The API answers `SERVICE_DISABLED_ERROR` until it is
  switched on. Example: `examples/rest_api/perps/twap.py`.
- Stops with a size, stops placed together with an order, and orders that wait
  for a price, on REST and ws-exec (Reya-Labs/reya-api-specs#148). The API
  answers `SERVICE_DISABLED_ERROR` until they are switched on.
  - `TriggerOrderParameters.qty`, refused before, is the most the stop closes.
    Without it the stop protects the whole position, as before.
  - `LimitOrderParameters.attached_triggers` takes a stop-loss and / or a
    take-profit (`AttachedTriggerParameters`) for what the order fills, and
    `TriggerOrderParameters.attached_triggers` the other half of a pair. The
    client signs each with a nonce of its own. If the order is accepted and the
    answer does not confirm these stops, as from a server that does not know them
    yet, the create raises `StopsUnconfirmedError`: its `response` has the ID of
    the accepted order. Read your open orders before you send anything again.
  - `LimitOrderParameters.trigger_px` and `trigger_direction` make the order wait
    until the mark price has risen (`ABOVE`) or fallen (`BELOW`) to that price.
  - `modify_order` can change the `qty` of a stop that has one, and carries
    `trigger_px` for a LIMIT that still waits.
  - A GTC or GTT stop that fires and rests no longer cancels its pair: the other
    one stays armed until the first has filled. Follow each `order_id` to its own
    end. A stop whose risk checks fail is cancelled alone.
- **Update before these orders are switched on.** The API then sends values that
  older versions of this SDK do not know, for every order of the wallet, also
  those placed in the app:
  - **`orderType: TWAP` breaks every version from 3.6.1.0 to 3.7.21.2.** One TWAP
    makes the whole answer unreadable, with all the other orders in it: a WebSocket
    `orderChanges` batch raises `WebSocketDataError` and your callback does not run,
    and a REST page of open orders or order history fails to parse. After you have
    updated, read your open orders and your executions to recover what such a batch
    held.
  - `cancelReason`: `ENTRY_NOT_FILLED`, `ATTACHED_STOP_FIRED` and `TWAP_SHORTFALL`.
    Versions 3.6.1.0 to 3.7.21.2 read them as `UNKNOWN`.
  - Request errors: `TRIGGER_ALREADY_CROSSED_ERROR` and
    `TRIGGER_COUNT_EXCEEDED_ERROR`. The same versions read them as `UNKNOWN` over
    REST; order entry over WebSocket keeps the text in `WsExecOperationError.code`.
  - `triggerDirection` (`ABOVE`, `BELOW`), `pairId`, `activeQty`,
    `attachedTriggers` and `twap` are new fields. The same versions read the order and leave
    them in `additional_properties`.
- Custom leverage (RET-299), regenerated from the specs `3.7.21`
  (Reya-Labs/reya-api-specs#135, with #144's leverage of up to two decimal
  places), which include the releases `3.7.17` to `3.7.20`.
  `ReyaTradingClient.update_leverage(symbol, leverage)` sets an account's
  leverage on one perp market through `POST /v2/updateLeverage`. Leverage has at
  most two decimal places (`10`, `"5.3"`, `"5.34"`) and is taken as an `int`, a
  `str` or a `decimal.Decimal`; a `float` is refused, as is a string with a
  leading zero, a value with more decimal places or one outside 1 to the
  market's `maxLeverage` (each a `ValueError` naming the rule). It is sent as the canonical decimal string (`"5.30"` goes as
  `"5.3"`). The client fetches the market's current definition, converts the
  leverage into the signed `customRisk`
  (`ceil(10**58 / (imMultiplierE18**2 * (100 * leverage)**2))`, integers only,
  which for a whole number is `ceil(10**54 / (imMultiplierE18**2 * leverage**2))`;
  `0` at `maxLeverage`, the reset), signs EIP-712 `SetAccountMarketCustomRisk`
  over the orders-gateway domain, and returns `UpdateLeverageResponse` once the
  update has taken effect, with its `txHash`. The struct carries no nonce: a
  signed update is valid until its deadline (at most 300 s ahead) and is applied
  at most once; resending an accepted one returns
  `LEVERAGE_UPDATE_ALREADY_SUBMITTED_ERROR`. The conversion lives in
  `sdk.reya_rest_api.auth.custom_leverage` (`parse_leverage`,
  `canonical_leverage`, `custom_risk_for_leverage_setting`) and the signer is
  `SignatureGenerator.sign_set_account_market_custom_risk`.
  `ReyaTradingClient.get_leverages()` reads `GET /v2/wallet/{address}/leverages`
  as `WalletLeverage` rows. `MarketDefinition` gains the exact, required
  `imMultiplier`; `PositionRisk` gains `leverage` and `initialMarginRequirement`.
  `leverage` in `UpdateLeverageResponse`, `WalletLeverage` and `PositionRisk`
  (REST and WebSocket) is the API's decimal string, passed through unconverted.
  `RequestErrorCode` gains `LEVERAGE_UPDATE_ALREADY_SUBMITTED_ERROR`,
  `LEVERAGE_UPDATE_IN_PROGRESS_ERROR`,
  `LEVERAGE_NOT_ALLOWED_ERROR` and `UPDATE_LEVERAGE_OTHER_ERROR`. The jump from
  specs `3.7.3` also regenerates the intervening releases into the generated
  packages only (no new high-level client methods or socket resources): the
  account summaries, position risk, funding payments and funding-rate history
  endpoints; candle volumes and trade counts; the `PARTIAL_FILL` cancel reason;
  fee tiers earned on `volume` over `lookbackWindowSeconds`; `3.7.17`'s
  `RequestErrorCode.MODIFY_ALREADY_HELD_ERROR` (REST and order-entry WebSocket),
  returned while an earlier modification of the same order is still delayed
  before it reaches the book, with that release's self-trade-prevention wording
  (the resting order is cancelled, not the incoming one) in the generated
  docstrings; `3.7.18`'s optional `PerpExecution.markPrice`; `3.7.19`'s optional
  `postOnlyMode` (`REJECT` or `SLIDE`) on create and modify order requests and on
  `Order` (REST and order-entry WebSocket), with the matching
  `POST_ONLY_WOULD_CROSS_ERROR` wording; `3.7.20`'s `PositionRisk` wording (the
  liquidation price moves collateral that tracks the market with the mark); and
  WebSocket models
  for account summaries, position risk, candles, wallet fills and disconnect
  notices. Those WebSocket models accept `null` in the fields the specs mark
  `nullable: true` (`AccountSummary.initialMarginRatio`,
  `liquidationMarginRatio` and `pricesUpdatedAt`; `PositionRisk.liquidationPrice`),
  which stay required: Modelina ignores the keyword, so
  `scripts/postprocess-nullable-fields.py` restores it from the shared schema
  after each WebSocket generation.
  Release order: publish this version only once the API with custom leverage
  (reya-off-chain-monorepo#3578), taking and returning leverage as a decimal
  string, is live on every environment the SDK targets, because
  `MarketDefinition.im_multiplier` and `PositionRisk.leverage` /
  `initial_margin_requirement` are required and `start()` fails against an older
  API, and an API that still returns whole-number leverage fails to parse.
  `CreateOrderResponse` and `ModifyOrderResponse` also require `limit_px` (specs
  `3.7.19`), which that API returns.
- Strategy examples in `examples/strategies/`: `mark_feed.py`, a reconnecting,
  staleness-aware mark-price feed on the market-summary channel (a mark older than
  10 s counts as stale), and `price_cross_entry.py`, which enters once with an IOC
  limit when the mark crosses a level, sized from a dollar amount and rounded down
  to the quantity step, then arms a whole-position `STOP_LOSS` once the fill shows
  in the position. It is a dry run unless `--live` is passed, and never resends an
  entry whose outcome is unclear. Offline tests in
  `tests/validation/test_strategy_examples.py`.
- Wallet transfer history (account ledger), regenerated from the
  specs `3.4.1`: `GET /v2/wallet/{address}/transfers` as
  `WalletDataApi.get_wallet_transfers` and `ReyaTradingClient.get_transfers`,
  returning `TransferList` — one `Transfer` per account side of every
  on-chain transfer leg (deposits, withdrawals, transfers, pool stakes, spot
  trades, auto-exchanges, perp fees and rebates, liquidation penalties),
  newest first, signed from the account's view, with `net_deposits_after`
  (net deposits, not `real_balance`), a `TransferType` label and, for perp
  fills settled after the on-chain fill link shipped, `fill_id` and `symbol`
  joining the entry to its `PerpExecution`. Pages by opaque cursor
  (`meta.next_cursor`, `CursorPaginationMeta`), filters by `type` and
  `start_time`/`end_time`, and never returns zero-amount legs. `TransferType` is a
  server-owned vocabulary: a label this SDK predates parses as `UNKNOWN`. The `walletTransfers` WebSocket
  channel (`/v2/wallet/{address}/transfers`) carries the same entries; subscribe
  through `socket.wallet.transfers(address)`. Live callbacks receive typed
  `WalletTransferUpdatePayload` messages.
- All three generated packages regenerated from the specs `3.3.0` tag, which
  adds two additive, optional groups of response fields. `PerpExecution` gains
  the Fee v3 fee decomposition — `protocolFeeCredit`, `referrerFeeCredit`,
  `takerRebateCredit` and `poolFeeCredit`, all rUSD — whose exact sum is the
  gross `takerFee` whenever they are present. They are present together on a
  Fee v3 fill and absent together on a pre-Fee v3 execution; the API never
  synthesizes a partial set, and `takerRebateCredit` is part of the gross taker
  debit rather than a net credit back to the taker. From `3.2.0`,
  `MarketSummary` also gains `oraclePrice` (the Stork `*USDMARK` index) and
  `SpotMarketSummary` gains `throttledMidPrice` (the spot orderbook mid,
  omitted on an empty or one-sided book).
- All three generated packages (`sdk/open_api`, `sdk/async_api`,
  `sdk/async_exec_api`) regenerated from the specs `3.1.0` tag:
  `Order.triggered` —
  the armed-vs-fired discriminator, since both states surface as `OPEN` — and
  the four SL/TP firing `CancelReason` members `OCO_SIBLING_FIRED`,
  `POSITION_CLOSED`, `RISK_REJECTED` and
  `PROTECTIVE_SELF_TRADE_SWEEP`. Until now `ReyaSocket` raised
  `WebSocketDataError` out of `on_message` on the first frame carrying any of
  them — which is every fired stop, because `OCO_SIBLING_FIRED` publishes on
  every fire.
- Typed read-side WebSocket account discovery via
  `socket.wallet.accounts(address)`, generated from the canonical
  `/v2/wallet/{address}/accounts` AsyncAPI channel.
- Trigger-order repricing: `ModifyOrderParameters` gains an `order_type` field
  (default `LIMIT`), and `build_modify_order_payload` signs and wires that order
  type instead of a hardcoded `LIMIT`. A `STOP_LOSS`/`TAKE_PROFIT` modify now
  reprices an armed trigger and requires `trigger_px` (rejected before signing
  otherwise). Its `qty` is now typed `Optional[str]`: a trigger modify passes
  `qty=None` (the signed quantity restates the ±int256.max full-position
  sentinel — protect the whole position — and `qty` is dropped from the wire), while a LIMIT modify still requires a real
  `qty`. Not a breaking change: `qty` keeps its original positional slot with no
  default and the new `order_type` is appended last, so every positional
  `ModifyOrderParameters(...)` call that was valid in 3.0.14 still binds
  unchanged; the default keeps LIMIT modifies byte-identical, and the trigger
  create/cancel wire contract is unchanged (omit `qty`; the signed quantity is
  the ±int256.max full-position sentinel, sign from `is_buy`).
- Server-extended enums degrade instead of breaking: `CancelReason`,
  `OrderStatus`, `RequestErrorCode`, `WsExecErrorCode`, `ExecutionType`,
  `AccountType` and `TierType` gain an `UNKNOWN` member that a value this SDK
  has never heard of resolves to. A matching engine that allocates a new
  cancel reason no longer costs the read-side stream a silently dropped frame,
  or a ws-exec caller an unparseable response to an order the server already
  acted on. The order-entry vocabularies (`OrderType`, `TimeInForce`) are
  deliberately excluded — a request the client cannot encode still fails loudly.
- `sdk.reya_ws_exec.ReyaWsExecClient`: high-level client for the new ws-exec
  WebSocket order-entry service. Mirrors `ReyaTradingClient`'s order surface
  (`create_limit_order`, `create_trigger_order`, `cancel_order`, `mass_cancel`)
  so users never have to hand-craft EIP-712 signatures or wire envelopes.
  Shares `ReyaTradingClient`'s per-wallet nonce manager so REST and WS-exec
  calls from the same process do not collide.
- Spot GTC `expires_after`: client-side validation that rejects past/zero
  values and caps the future-distance at 24h before signing.

### Changed
- **BREAKING (generated read-side models): `sdk.async_api.depth.Depth` is
  replaced by `sdk.async_api.depth_snapshot.DepthSnapshot` and
  `sdk.async_api.depth_update.DepthUpdate`.** The subscribe frame carries a
  bounded `DepthSnapshot` (at most 100 levels per side on the WebSocket) and
  every `channel_data` frame carries a `DepthUpdate` describing the transition
  from one bounded view to the next; `MarketDepthUpdatePayload.data` is now
  typed `DepthUpdate`. Field names and their semantics are unchanged, so
  migration is the import and the type name. The REST `sdk.open_api` `Depth`
  model is unaffected.
- **BREAKING (generated models): `RequestErrorCode.TRIGGER_REQUIRES_GTC_ERROR`
  is gone** — a trigger no longer has to be `GTC`. The tagged spec replaces it
  with `TRIGGER_IOC_MUST_NOT_EXPIRE_ERROR` and
  `TRIGGER_LIMIT_OUTSIDE_BAND_ERROR`.
- A LIMIT modify now refuses `reduce_only=True` and a restated `IOC`
  `time_in_force` client-side, matching the guards the trigger-modify path
  already had. Neither shape can name a resting order — reduce-only is
  perp-IOC-only and IOC never rests — so both were guaranteed server rejections
  bought with a spent nonce.
- **BREAKING: `TriggerOrderParameters` now REQUIRES `limit_px` and
  `time_in_force`.** `limit_px` is the worst-acceptable execution price of the
  child the trigger fires into; the client no longer synthesizes one when it is
  omitted (the old direction-aware sentinel — one tick for sells, the largest
  tick-aligned price under the ME's MAX_PRICE for buys — is gone: the venue
  admits a fired child's limit price on its own rules, so there is no price
  that always executes).
  `time_in_force` chooses what the stop BECOMES when it fires (`GTC`/`GTT`/`IOC`)
  and flows into both the EIP-712 digest and the `timeInForce` wire key, which
  the backend now requires on every create. A `GTT` trigger must carry a future
  `expires_after` — one deadline covering both the armed trigger's lifetime and
  the fired child's on-chain settlement, so the settlement-headroom rule applies
  to it — while `GTC` and `IOC` triggers must omit it. Migration: pass the two
  new fields explicitly; a call that omitted them raises `TypeError` rather than
  signing a price you did not choose. Note that `time_in_force` is inserted
  BEFORE `expires_after`, and this is a plain `@dataclass` (no runtime type
  validation): a caller that passed `expires_after` POSITIONALLY binds it to
  `time_in_force` silently instead of raising. Pass trigger parameters by
  keyword.
- Trigger modifies no longer require `GTC`. `time_in_force` and `expires_after`
  are restate-immutable on an armed trigger: restating the armed values is
  admitted, and a change that lands on an impossible shape is refused
  client-side with a message pointing at cancel-and-recreate.
- The ws-exec quickstart now defaults to the current devnet endpoint and exposes
  offline-testable URL/order builders.
- **BREAKING (server-driven, SDK-passthrough): `start_time` / `end_time` on
  market-data executions, busts, and candle endpoints are now interpreted by
  the server as Unix-milliseconds since epoch (not sequence numbers).** The
  Python parameter type is unchanged (`Optional[int]`) so this is invisible
  to typed callers, but pagination code that was using `last.sequence_number`
  needs to switch to `last.timestamp`. Affected endpoints:
  - `MarketDataApi.get_market_perp_executions`
  - `MarketDataApi.get_market_spot_executions`
  - `MarketDataApi.get_market_spot_execution_busts`
  - `WalletDataApi.get_wallet_perp_executions`
  - `WalletDataApi.get_wallet_spot_executions`
  - `WalletDataApi.get_wallet_spot_execution_busts`
  - `MarketDataApi.get_candle_history`

  Migration:
  ```python
  # Before
  page2 = await client.markets.get_market_perp_executions(
      symbol, start_time=last.sequence_number
  )
  # After
  page2 = await client.markets.get_market_perp_executions(
      symbol, start_time=last.timestamp,  # ms since epoch
  )
  ```

  A follow-up SDK release will introduce explicit `start_time_ms` /
  `end_time_ms` parameter names so the unit is in the symbol — tracked
  in the spec repo.

### Removed
- `sdk.reya_rpc` no longer bridges funds between Reya Network and another
  chain. The Socket bridge helpers are removed: `bridge_in_from_arbitrum`,
  `bridge_out_to_arbitrum`, `BridgeInParams`, `BridgeOutParams`, the generic
  `bridge_in` and `bridge_out` behind them, `calculate_socket_fees`, the
  `SocketVaultWithPayload` and `SocketControllerWithPayload` ABIs, and the
  examples `examples/rpc/bridge_in_and_deposit.py` and
  `examples/rpc/withdraw_and_bridge_out.py`. `BridgeFeeExceededError` and
  `NetworkConfigurationError`, which only those helpers raised, go with them.
  Config that only those helpers read is removed too: `get_config()` no longer
  returns the `periphery` and `usdc` contracts, `get_network_addresses()` no
  longer returns `periphery_address` and `usdc_address`, and
  `load_contract_abis()` no longer loads the `PeripheryProxy` ABI, which held
  only the two Socket entry points. To move funds in or out of Reya Network,
  bridge through the Reya app. `create_account`, `deposit`, `withdraw`,
  `transfer`, `stake` and `unstake` are not affected by this removal.
- `sdk.reya_rpc` dropped helpers that cannot work any more. `trade`/`TradeParams`
  and `examples/rpc/trade_execution.py` sent the legacy AMM `MatchOrder` core
  command, which mainnet stopped accepting at the 28 Sep cutover;
  `CommandType.MatchOrder` goes with them. `update_oracle_prices` and its
  example are gone too. Config that only those helpers read is removed:
  `get_config()` no longer returns `exchange_id`, `passive_pool_account_id` or
  the `multicall`, `oracle_adapter` and `passive_perp` contracts, and
  `load_contract_abis()` no longer loads their ABIs.
- `sdk.reya_rpc` no longer supports chain `89346162`. Its addresses pointed at
  the retired Cronos deployment, not devnet1, so `get_network_addresses` and
  `get_config` now raise `InvalidChainIdError` for any chain other than 1729,
  and `bridge_in_from_arbitrum_sepolia` / `bridge_out_to_arbitrum_sepolia` are
  removed. To fund devnet1 accounts, use the `cast` steps in
  `docs/spot-account-topup.md`, which now lists devnet1's Core.

### Fixed
- `create_account`, `stake`, `unstake` and the approve step of `deposit`
  called web3 `.transact()`, which only works when the RPC
  node holds the key, so they failed against any public RPC. They now sign
  locally with the configured key, like `withdraw` and `transfer` already did,
  through the shared `sign_and_send` helper.
- Trigger admission lost its price ceiling when the `limit_px` sentinel was
  deleted: the client accepted any positive price at all. Both `limit_px` and
  `trigger_px` are checked against the matching engine's price domain again —
  MIN_PRICE (0.000000001) through MAX_PRICE (562949.953421312), the same domain
  the engine's own `validate_place` enforces. Below MIN_PRICE the E18 scaling in
  the signer truncated the price to zero, so a sub-nano price used to be signed
  as 0 before the wire string was refused. The per-market trigger limit band is
  NOT mirrored client-side: it is a matching-engine setting, it is published
  nowhere, and a `limit_px` outside it comes back as
  `TRIGGER_LIMIT_OUTSIDE_BAND_ERROR`.
- A `STOP_LOSS`/`TAKE_PROFIT` on a spot symbol was refused with a message about
  market metadata. Spot markets arm no triggers at all, so the refusal now says
  so.
- A plain string where the SDK documents an enum (`time_in_force="GTC"`,
  `trigger_type="STOP_LOSS"`) claimed the per-wallet nonce and then died on
  `AttributeError: 'str' object has no attribute 'value'` while building the
  wire payload — the order was never sent, but the counter had advanced.
  `TimeInForce`/`OrderType` are now normalised in one place ahead of the nonce,
  so the string form is accepted and produces the same payload as the enum,
  and an unrecognised value raises the named `ValueError` with the nonce
  untouched.
- `is_buy` is now required to be a real `bool` on all three builders. A truthy
  string such as `"false"` signed the buy-side sentinel while the ws-exec wire
  coerced `isBuy: false`, which the venue could only report as a signature
  mismatch.
- Every price the builders emit is rendered with `format(value, "f")`. Only the
  trigger-create `limitPx` was; `triggerPx`, the LIMIT-create `limitPx` and both
  modify prices used `str()`, so a `Decimal("0.0000001")` reached the wire as
  `"1E-7"` and the server's ethers `FixedNumber` parser rejected it with
  `INVALID_ARGUMENT` — after the nonce and the signature.
- Repricing a GTT order in its final minute is no longer refused for a deadline
  the client chose itself. The DEFAULT `deadline` is clamped to just under an
  `expires_after` nearer than 60s, so restating an armed trigger's
  restate-immutable expiry — the only legal thing a reprice does with it — is
  admitted. An explicitly passed `deadline` is unchanged.
- `limit_px=None` raised a bare `TypeError` from `Decimal`, and a `None` or
  unmapped `time_in_force` carrying an `expires_after` raised `AttributeError`
  from the coupling message's own f-string, shadowing the intended
  "Unsupported time_in_force" `ValueError`. Both now name the field.
- The per-wallet nonce was claimed before the last few refusals on the create
  and modify paths, so a rejected order still advanced the counter. An
  unmapped `time_in_force` / `order_type` now raises a named `ValueError`
  instead of a bare `KeyError`, and every refusal on all three builders
  precedes the nonce.
- `build_create_limit_order_payload` and `build_modify_order_payload` refuse an
  `IOC` order carrying `expires_after`. IOC never rests, so the server rejected
  it after the nonce was already spent; the trigger path already covered all
  three time-in-force arms.
- `examples/rest_api/spot/test_rate_limit.py` was matching pytest's default
  test-collection pattern and would have been picked up by `pytest`, running
  8 verification tests against a live API per run. Renamed to
  `verify_rate_limits.py`; `examples/` is now excluded from `pyproject.toml`'s
  `norecursedirs`; added a hard mainnet guard.
- `verify_rate_limits.py:269` no longer raises `IndexError` when Step 1
  rejected both orders — it now logs a warning and returns early.
- `depth_market_maker.py`: oracle-dead path no longer quotes ETH at the
  hardcoded `$0.10` fallback. The market maker now halts the cycle when
  `reference_price == 0`. The `with_http_retry` wrapper now (a) takes an
  explicit `is_idempotent` flag and refuses to retry create-order calls
  unless the caller passes a stable `client_order_id` and (b) recognises
  HTTP-400 `"rate limit"` bodies as transient. The startup `mass_cancel`
  is now wrapped in `with_http_retry`, and `state.open_orders.clear()`
  is now lock-protected.
