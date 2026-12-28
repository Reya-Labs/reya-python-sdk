"""
Reya Trading Client - Main entry point for the Reya Trading API.

This module provides a client for interacting with the Reya Trading REST API.
The order entry surface is unified across spot and perp markets — all orders
flow through the same `Order` EIP-712 envelope and matching-engine pipeline.
"""

from typing import Any, NamedTuple, Optional

import logging
import threading
import time
from collections.abc import Sequence
from decimal import Decimal

from sdk._version import SDK_VERSION
from sdk.open_api.api.market_data_api import MarketDataApi
from sdk.open_api.api.order_entry_api import OrderEntryApi
from sdk.open_api.api.reference_data_api import ReferenceDataApi
from sdk.open_api.api.wallet_data_api import WalletDataApi
from sdk.open_api.api_client import ApiClient
from sdk.open_api.configuration import Configuration
from sdk.open_api.models.account import Account
from sdk.open_api.models.account_balance import AccountBalance
from sdk.open_api.models.asset_oracle_price import AssetOraclePrice
from sdk.open_api.models.cancel_all_after_request import CancelAllAfterRequest
from sdk.open_api.models.cancel_all_after_response import CancelAllAfterResponse
from sdk.open_api.models.cancel_order_request import CancelOrderRequest
from sdk.open_api.models.cancel_order_response import CancelOrderResponse
from sdk.open_api.models.create_order_request import CreateOrderRequest
from sdk.open_api.models.create_order_response import CreateOrderResponse
from sdk.open_api.models.execution_bust_list import ExecutionBustList
from sdk.open_api.models.limit_modify_order_request import LimitModifyOrderRequest
from sdk.open_api.models.market_definition import MarketDefinition
from sdk.open_api.models.mass_cancel_request import MassCancelRequest
from sdk.open_api.models.mass_cancel_response import MassCancelResponse
from sdk.open_api.models.modify_order_request import ModifyOrderRequest
from sdk.open_api.models.modify_order_response import ModifyOrderResponse
from sdk.open_api.models.order import Order
from sdk.open_api.models.order_history_list import OrderHistoryList
from sdk.open_api.models.order_type import OrderType
from sdk.open_api.models.perp_execution_list import PerpExecutionList
from sdk.open_api.models.position import Position
from sdk.open_api.models.spot_execution_list import SpotExecutionList
from sdk.open_api.models.time_in_force import TimeInForce
from sdk.open_api.models.transfer_list import TransferList
from sdk.open_api.models.transfer_type import TransferType
from sdk.open_api.models.trigger_direction import TriggerDirection
from sdk.open_api.models.trigger_modify_order_request import TriggerModifyOrderRequest
from sdk.open_api.models.twap_schedule import TwapSchedule
from sdk.open_api.models.update_leverage_request import UpdateLeverageRequest
from sdk.open_api.models.update_leverage_response import UpdateLeverageResponse
from sdk.open_api.models.wallet_configuration import WalletConfiguration
from sdk.open_api.models.wallet_leverage import WalletLeverage
from sdk.reya_rest_api.auth.custom_leverage import (
    LeverageInput,
    canonical_leverage,
    custom_risk_for_leverage_setting,
    parse_im_multiplier,
)
from sdk.reya_rest_api.auth.signatures import OrderTypeInt, SignatureGenerator, TimeInForceInt
from sdk.reya_rest_api.config import TradingConfig, get_config

from .attached_stops import require_stops_placed
from .models.orders import (
    AttachedTriggerParameters,
    LimitOrderParameters,
    ModifyOrderParameters,
    TriggerOrderParameters,
    TwapOrderParameters,
)

# Two INDEPENDENT signed time fields:
#   - `deadline`     — EIP-712 signature-validity window, enforced off-chain at
#                      entry ONLY (on-chain verification skips the deadline).
#                      Bounds how long a signed payload may be submitted;
#                      irrelevant once the order rests.
#   - `expiresAfter` — the on-chain ORDER LIFETIME, enforced at settlement and by
#                      the matching engine. The signed no-expiry encoding is
#                      zero, but REST/WS JSON omits `expiresAfter` for no-expiry.
# The two are independent. GTC and IOC sign the no-expiry value (GTC rests until
# filled or cancelled; IOC never rests, so its lifetime is moot) with a short
# entry-only `deadline`. Only GTT orders carry a non-zero `expiresAfter`, which
# must be greater than the `deadline` (the order has to outlive its own entry
# window).
DEFAULT_DEADLINE_S = 60  # signature-validity window (entry only), all order types.
PERPETUAL_LIFETIME = 0  # signed no-expiry encoding (GTC rests; IOC moot).

# A TWAP's default `expiresAfter` outlasts the run and the settlement headroom by
# this much, for the time until the engine receives it.
TWAP_EXPIRY_SLACK_S = 300

# The ME's price domain in E9 fixed point: MIN_PRICE is 1 (1e-9) and MAX_PRICE
# is 2^49 (≈ 562,949.95). Below MIN_PRICE the E18 scaling in `sign_order`
# truncates the signed price to zero, so the floor is enforced client-side.
_ME_MIN_PRICE = Decimal(1) / Decimal(10**9)
_ME_MAX_PRICE = Decimal(1 << 49) / Decimal(10**9)

# cancelAllAfter (dead-man's-switch) countdown bounds. `timeoutMs` must be 0
# (disarm) or within [min, max]; each call replaces the running countdown.
CANCEL_ALL_AFTER_DISARM_MS = 0
CANCEL_ALL_AFTER_MIN_TIMEOUT_MS = 5_000
CANCEL_ALL_AFTER_MAX_TIMEOUT_MS = 60_000

# POST /v2/updateLeverage refuses a deadline more than this far ahead
# (ORDER_DEADLINE_TOO_HIGH_ERROR). A signed update carries no nonce: its deadline,
# enforced on chain, is the only bound on how long it stays executable, so the
# client defaults to the same short window as its other signed envelopes.
UPDATE_LEVERAGE_MAX_DEADLINE_S = 300

# Spot/perp namespace discriminator on the unified marketId, mirroring the
# off-chain market-id namespace convention. Perp market ids are the raw on-chain
# core id (well below 1e10); spot market ids are `core_id + 1e10`. Used to gate
# market-type-conditional wire fields like `reduceOnly` without an extra network
# round-trip.
_SPOT_MARKET_ID_OFFSET = 10_000_000_000


def _reject_zero_deadline(deadline: int) -> None:
    """A signed envelope deadline must be explicit.

    Zero is refused at intake: the settlement calldata builder would otherwise
    infer the deadline from `expiresAfter`, and the reconstructed digest would
    recover the wrong signer whenever the two differ.
    """
    if deadline == 0:
        raise ValueError("deadline must be an explicit non-zero signature-validity window")


def _require_strict_bool(name: str, value: Any) -> None:
    """Refuse a non-``bool`` where the signed field and the wire field are both
    booleans.

    A truthy string such as ``"false"`` signs one side and serializes the other,
    which the venue can only report as a signature mismatch. Refused before a
    nonce is claimed instead.
    """
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a bool (got {value!r})")


def _require_price(value: Optional[str], name: str) -> Decimal:
    """Parse a caller-supplied price, naming the field when it is absent.

    ``Decimal(None)`` raises a bare ``TypeError`` that names neither the field
    nor the requirement.
    """
    if value is None:
        raise ValueError(f"{name} is required")
    return Decimal(value)


def _wire_price(price: Decimal) -> str:
    """Render a price for the wire as a plain decimal, never scientific notation.

    ``str(Decimal("0.0000001"))`` is ``"1E-7"``, which the server's ethers
    ``FixedNumber`` parser rejects with INVALID_ARGUMENT. Every price the
    builders emit goes through here.
    """
    return format(price, "f")


def _require_price_in_engine_domain(name: str, price: Decimal) -> None:
    """Refuse a price outside the ``[MIN_PRICE, MAX_PRICE]`` domain the engine's
    ``validate_place`` enforces."""
    if price <= 0:
        raise ValueError(f"{name} must be a positive price (got {price})")
    if price < _ME_MIN_PRICE:
        raise ValueError(
            f"{name} {_wire_price(price)} is below the matching engine's minimum price " f"{_wire_price(_ME_MIN_PRICE)}"
        )
    if price > _ME_MAX_PRICE:
        raise ValueError(
            f"{name} {price} exceeds the matching engine's maximum price " f"{format(_ME_MAX_PRICE.normalize(), 'f')}"
        )


def _require_settlement_headroom(expires_after: int, headroom_s: int, now_s: int) -> None:
    """Refuse a lifetime that does not outlast the settlement headroom.

    This is independent of the `expiresAfter > deadline` coupling: a caller that
    pins a short deadline satisfies that check while still signing a lifetime
    the engine refuses. Failing here names the rule instead of burning a nonce
    on an order that cannot be admitted.
    """
    if expires_after == PERPETUAL_LIFETIME:
        return
    earliest_admissible = now_s + headroom_s
    if expires_after <= earliest_admissible:
        raise ValueError(
            f"expires_after={expires_after} does not outlast the {headroom_s}s settlement "
            f"headroom (needs > {earliest_admissible}). Set REYA_SETTLEMENT_HEADROOM_S to the "
            "target deployment's value if it runs a different one."
        )


_RESTATE_IMMUTABLE_REMEDY = (
    " time_in_force and expires_after are restate-immutable on an armed trigger: restate the armed "
    "values, or cancel the trigger and create a new one to change them."
)


def _require_trigger_expiry_coupling(
    time_in_force: TimeInForce, expires_after: int, deadline: int, on_modify: bool = False
) -> None:
    """Enforce the TIF <-> `expiresAfter` coupling for a STOP_LOSS / TAKE_PROFIT.

    A trigger's signed `timeInForce` is what the stop BECOMES when it fires, and
    only GTT carries a lifetime. The single `expiresAfter` covers both phases —
    the armed trigger and the fired child's on-chain settlement — so a GTT
    trigger must carry a future one and GTC/IOC must omit it.

    A modify restates both immutably and the client cannot read the armed values
    back off the resting order, so these shape rules are the whole of what it can
    check: a TIF or expiry change that lands on an impossible shape is refused
    here, one that lands on a legal shape is the matching engine's
    INPUT_VALIDATION_ERROR. Every refusal on that path names the remedy.
    """
    remedy = _RESTATE_IMMUTABLE_REMEDY if on_modify else ""
    if time_in_force == TimeInForce.GTT:
        if expires_after == PERPETUAL_LIFETIME:
            raise ValueError("GTT trigger orders require a non-zero expires_after greater than deadline." + remedy)
        if expires_after <= deadline:
            raise ValueError("GTT expires_after must be greater than deadline." + remedy)
    elif expires_after != PERPETUAL_LIFETIME:
        raise ValueError(f"{time_in_force.value} trigger orders must omit expires_after." + remedy)


def _require_limit_expiry_coupling(time_in_force: TimeInForce, expires_after: int, deadline: int) -> None:
    """Enforce the TIF <-> `expiresAfter` coupling for a LIMIT order.

    Only GTT carries a lifetime. GTC rests until it is filled or cancelled and
    IOC never rests at all, so the off-chain validator refuses an `expiresAfter`
    on either — refuse it here instead of burning a nonce on it.
    """
    if time_in_force == TimeInForce.GTT:
        if expires_after == PERPETUAL_LIFETIME:
            raise ValueError("GTT orders require a non-zero expires_after greater than deadline")
        if expires_after <= deadline:
            raise ValueError("GTT expires_after must be greater than deadline")
    elif expires_after != PERPETUAL_LIFETIME:
        raise ValueError(f"{time_in_force.value} orders must omit expires_after")


def _default_deadline(now_s: int, expires_after: int) -> int:
    """Pick the entry window for a caller that passed no explicit ``deadline``.

    An order has to outlive its own entry window, so the default window is
    shortened to end just before an expiry closer than ``DEFAULT_DEADLINE_S``.
    Without the clamp, restating an armed trigger's restate-immutable
    ``expires_after`` in its final minute — the only legal thing a reprice does
    with that field — is refused for a deadline the client chose itself.
    """
    deadline = now_s + DEFAULT_DEADLINE_S
    if expires_after != PERPETUAL_LIFETIME and now_s < expires_after <= deadline:
        return expires_after - 1
    return deadline


def _require_update_leverage_deadline(deadline: Any, now_s: int) -> None:
    """Refuse a leverage-update deadline the API is certain to reject.

    Checked against the local clock before signing; the server re-checks
    against its own, so a skewed clock can still see it refused.
    """
    if isinstance(deadline, bool) or not isinstance(deadline, int):
        raise ValueError(f"deadline must be whole Unix seconds (got {deadline!r})")
    if deadline <= now_s:
        raise ValueError(f"deadline {deadline} has already passed (now {now_s})")
    if deadline > now_s + UPDATE_LEVERAGE_MAX_DEADLINE_S:
        raise ValueError(
            f"deadline must be at most {UPDATE_LEVERAGE_MAX_DEADLINE_S} seconds ahead "
            f"(got {deadline}, latest {now_s + UPDATE_LEVERAGE_MAX_DEADLINE_S})"
        )


def _reject_zero_client_order_id(client_order_id: Optional[int]) -> None:
    if client_order_id == 0:
        raise ValueError("client_order_id must be omitted rather than set to 0")


def _strip_absent_json_fields(payload: dict) -> dict:
    """Drop optional JSON fields that are absent after signature construction."""
    return {
        key: value
        for key, value in payload.items()
        if value is not None and not (key == "expiresAfter" and value == PERPETUAL_LIFETIME)
    }


_ORDER_TYPE_TO_INT: dict[OrderType, OrderTypeInt] = {
    OrderType.LIMIT: OrderTypeInt.LIMIT,
    OrderType.STOP_LOSS: OrderTypeInt.STOP_LOSS,
    OrderType.TAKE_PROFIT: OrderTypeInt.TAKE_PROFIT,
    OrderType.TWAP: OrderTypeInt.TWAP,
}

# Maps the public OpenAPI `TimeInForce` to the signed uint8 (0=GTC, 1=IOC, 2=GTT).
_TIME_IN_FORCE_TO_INT: dict[TimeInForce, TimeInForceInt] = {
    TimeInForce.GTC: TimeInForceInt.GTC,
    TimeInForce.IOC: TimeInForceInt.IOC,
    TimeInForce.GTT: TimeInForceInt.GTT,
}


def _resolve_order_type(order_type: Any) -> tuple[OrderType, OrderTypeInt]:
    """Normalise an order type to its enum member and the signed uint8.

    Accepts an ``OrderType`` or its plain string value; the resolved member is
    what the wire payload renders, so a caller passing ``"STOP_LOSS"`` never
    reaches a ``.value`` lookup on a ``str``. Resolved BEFORE a nonce is
    claimed: a bare `KeyError` or `AttributeError` further down would leave the
    per-wallet counter advanced for an order that was never sent.
    """
    try:
        resolved = OrderType(order_type)
        return resolved, _ORDER_TYPE_TO_INT[resolved]
    except (KeyError, ValueError, TypeError):
        raise ValueError(f"Unsupported order_type: {order_type!r}. Expected one of {[t.value for t in OrderType]}")


def _resolve_time_in_force(time_in_force: Any) -> tuple[TimeInForce, TimeInForceInt]:
    """Normalise a time in force to its enum member and the signed uint8.

    Same contract as :func:`_resolve_order_type`, and the same reason: the TIF
    is rendered on the wire and named in the expiry-coupling messages, so it is
    resolved before either can touch it.
    """
    try:
        resolved = TimeInForce(time_in_force)
        return resolved, _TIME_IN_FORCE_TO_INT[resolved]
    except (KeyError, ValueError, TypeError):
        raise ValueError(
            f"Unsupported time_in_force: {time_in_force!r}. Expected one of {[t.value for t in TimeInForce]}"
        )


def _stop_qty(qty: Optional[str]) -> Decimal:
    """The size a STOP_LOSS / TAKE_PROFIT signs: 0, for the whole position, without a `qty`."""
    if qty is None:
        return Decimal(0)
    size = Decimal(qty)
    if size <= 0:
        raise ValueError(f"qty must be positive (got {qty}); omit it to protect the whole position")
    return size


def _twap_schedule(params: TwapOrderParameters) -> TwapSchedule:
    """The schedule of a TWAP; its bounds are those of the API's schema."""
    fields = {
        "durationSecs": params.duration_secs,
        "intervalSecs": params.interval_secs,
        "slippageBps": params.slippage_bps,
        "randomize": params.randomize,
    }
    schedule = TwapSchedule.model_validate({name: value for name, value in fields.items() if value is not None})
    if params.duration_secs % params.interval_secs != 0 or params.duration_secs < 2 * params.interval_secs:
        raise ValueError("duration_secs must be a whole multiple of interval_secs, for at least 2 slices")
    return schedule


class _AttachedTrigger(NamedTuple):
    """An attached stop whose fields have been checked and which is ready to sign."""

    order_type: OrderType
    order_type_int: OrderTypeInt
    trigger_price: Decimal
    limit_price: Decimal
    time_in_force: TimeInForce
    time_in_force_int: TimeInForceInt
    expires_after: int


class ResourceManager:
    """Manages all API resources."""

    def __init__(self, api_client: ApiClient):
        self.orders = OrderEntryApi(api_client)
        self.wallet = WalletDataApi(api_client)
        self.markets = MarketDataApi(api_client)
        self.reference = ReferenceDataApi(api_client)


class ReyaTradingClient:
    """
    Client for interacting with the Reya Trading API.

    Order entry, cancellation, and mass-cancel are unified across spot and
    perp markets — the matching engine handles routing based on `symbol` and
    `orderType`.
    """

    # Class-level nonce tracking per wallet address (shared across instances)
    _wallet_nonces: dict[str, int] = {}
    _wallet_nonce_lock = threading.Lock()

    def __init__(self, config: Optional[TradingConfig] = None):
        self._symbol_to_market_id: dict[str, int] = {}
        self._initialized = False

        self.logger = logging.getLogger("reya_trading.client")
        self._config = config if config is not None else get_config()
        self._signature_generator = SignatureGenerator(self._config)

        api_config = Configuration(host=self._config.api_url)
        self.logger.info(f"API URL: {api_config.host}")
        api_client = ApiClient(api_config)

        api_client.set_default_header("X-SDK-Version", f"reya-python-sdk/{SDK_VERSION}")
        api_client.set_default_header("User-Agent", f"reya-python-sdk/{SDK_VERSION}")

        self._resources = ResourceManager(api_client)
        self._api_client = api_client

    async def start(self) -> None:
        await self._load_market_definitions()

    async def _load_market_definitions(self) -> None:
        """Load both perp and spot market definitions."""
        market_definitions: list[MarketDefinition] = await self.reference.get_perp_market_definitions()
        spot_market_definitions = await self.reference.get_spot_market_definitions()

        # Both fetches finish BEFORE anything is published, and the swap below
        # contains no await, so no caller can observe a perp-only symbol map.
        symbol_to_market_id = {market.symbol: market.market_id for market in market_definitions}
        for market in spot_market_definitions:
            symbol_to_market_id[market.symbol] = market.market_id

        self._symbol_to_market_id = symbol_to_market_id
        self._initialized = True

        perp_count = len(market_definitions)
        spot_count = len(spot_market_definitions)
        total_markets = perp_count + spot_count
        self.logger.info(f"Loaded {total_markets} market definitions ({perp_count} perp, {spot_count} spot)")

    def _get_next_nonce(self) -> int:
        """Generate a strictly-increasing per-wallet nonce.

        Microsecond timestamp as base, advanced past any prior nonce in the
        same wallet to prevent races when multiple orders are signed in
        quick succession. Per-wallet at the class level so multiple client
        instances sharing a wallet share the same counter.
        """
        wallet_address = self._config.owner_wallet_address.lower()

        with ReyaTradingClient._wallet_nonce_lock:
            current_time_nonce = int(time.time() * 1_000_000)
            last_nonce = ReyaTradingClient._wallet_nonces.get(wallet_address, 0)
            new_nonce = max(current_time_nonce, last_nonce + 1)
            ReyaTradingClient._wallet_nonces[wallet_address] = new_nonce
            return new_nonce

    def get_market_id_from_symbol(self, symbol: str) -> int:
        if not self._initialized:
            raise ValueError("Client not initialized. Call start() first.")

        market_id = self._symbol_to_market_id.get(symbol)
        if market_id is None:
            available_symbols = list(self._symbol_to_market_id.keys())
            raise ValueError(f"Unknown symbol '{symbol}'. Available symbols: {available_symbols}")

        return market_id

    def _require_trigger_prices_valid(self, symbol: str, trigger_px: Decimal, limit_px: Decimal) -> None:
        """Refuse a trigger the venue cannot admit on price domain alone.

        The per-market limit band is NOT mirrored here: it is a matching-engine
        setting, it is not published on the API, and a client cannot compute it.
        A `limit_px` the band does not admit comes back as
        TRIGGER_LIMIT_OUTSIDE_BAND_ERROR from admission.

        What IS checkable locally is the `[MIN_PRICE, MAX_PRICE]` domain both
        prices share with the engine's `validate_place`, and the perp-only rule.
        """
        _require_price_in_engine_domain("limit_px", limit_px)
        _require_price_in_engine_domain("trigger_px", trigger_px)

        if not self._initialized:
            raise ValueError("Client not initialized. Call start() first.")
        if self.get_market_id_from_symbol(symbol) >= _SPOT_MARKET_ID_OFFSET:
            raise ValueError(f"orders with a trigger price are perp-only; '{symbol}' is a spot market.")

    @property
    def orders(self) -> OrderEntryApi:
        return self._resources.orders

    @property
    def wallet(self) -> WalletDataApi:
        return self._resources.wallet

    @property
    def markets(self) -> MarketDataApi:
        return self._resources.markets

    @property
    def reference(self) -> ReferenceDataApi:
        return self._resources.reference

    @property
    def config(self) -> TradingConfig:
        return self._config

    @property
    def signature_generator(self) -> SignatureGenerator:
        return self._signature_generator

    def get_next_nonce(self) -> int:
        return self._get_next_nonce()

    @property
    def signer_wallet_address(self) -> str:
        return self._signature_generator.signer_wallet_address

    @property
    def owner_wallet_address(self) -> str:
        """
        Wallet that owns ACCOUNT_ID. The signer wallet is either this wallet
        or one with delegated trading permission.
        """
        return self._config.owner_wallet_address

    async def get_asset_oracle_price(self, asset: str) -> AssetOraclePrice:
        """Fetch a single asset Stork oracle price from /assetOraclePrices."""
        target = asset.upper()
        prices = await self.markets.get_asset_oracle_prices()
        for price in prices:
            if price.asset.upper() == target:
                return price

        available_assets = ", ".join(sorted(price.asset for price in prices))
        raise RuntimeError(f"Asset oracle price not found for {asset}. Available assets: {available_assets}")

    async def get_market_mark_price(self, symbol: str) -> str:
        """Fetch a perp market's mark price from /perpMarket/{symbol}/summary."""
        summary = await self.markets.get_perp_market_summary(symbol)
        if summary.mark_price is None:
            raise RuntimeError(f"Market summary for {symbol} did not include markPrice")
        return summary.mark_price

    async def get_market_mid_price(self, symbol: str) -> str:
        """Fetch a perp market's throttled mid price from /perpMarket/{symbol}/summary."""
        summary = await self.markets.get_perp_market_summary(symbol)
        if summary.throttled_mid_price is None:
            raise RuntimeError(f"Market summary for {symbol} did not include throttledMidPrice")
        return summary.throttled_mid_price

    def build_create_limit_order_payload(self, params: LimitOrderParameters) -> tuple[dict, int]:
        """Build the camelCase wire payload for a createOrder LIMIT request and
        return ``(payload, nonce)``.

        Pure (no I/O). The payload round-trips through both the REST
        ``CreateOrderRequest`` (OpenAPI) and the ws-exec ``CreateOrderRequest``
        (AsyncAPI) — they share field names — so the ws-exec transport reuses
        this exact unified signing path instead of duplicating it.
        """
        if self.config.account_id is None:
            raise ValueError("Account ID is required for order signing")
        if self._signature_generator is None:
            raise ValueError("Signature generator is required for order signing")

        market_id = self.get_market_id_from_symbol(params.symbol)
        is_spot_market = market_id >= _SPOT_MARKET_ID_OFFSET
        time_in_force, time_in_force_int = _resolve_time_in_force(params.time_in_force)
        is_ioc = time_in_force == TimeInForce.IOC
        is_perp_ioc = is_ioc and not is_spot_market
        _require_strict_bool("is_buy", params.is_buy)
        _reject_zero_client_order_id(params.client_order_id)
        limit_price = _require_price(params.limit_px, "limit_px")

        # `deadline` (entry-time signature validity) and `expiresAfter` (on-chain
        # order lifetime) are independent — see the constants block. Defaults:
        #   - deadline     → a short entry window ending at now + 60s, or just
        #                    before an earlier `expiresAfter`
        #   - expiresAfter → omitted in JSON for no-expiry orders; signed as
        #                    the no-expiry value (GTC rests until filled or
        #                    cancelled; IOC never rests, so its lifetime is moot)
        # An explicit `params.deadline` / `params.expires_after` overrides each
        # field independently.
        now_s = int(time.time())
        expires_after = params.expires_after if params.expires_after is not None else PERPETUAL_LIFETIME
        deadline = params.deadline if params.deadline is not None else _default_deadline(now_s, expires_after)
        client_order_id = params.client_order_id if params.client_order_id is not None else 0

        # TIF <-> expiresAfter coupling (mirrors the off-chain validator + the ME):
        # GTC never expires; GTT always expires strictly after the deadline.
        # IOC never rests, so a lifetime on one is refused too. Fail fast before signing.
        _reject_zero_deadline(deadline)
        _require_limit_expiry_coupling(time_in_force, expires_after, deadline)
        _require_settlement_headroom(expires_after, self._config.settlement_headroom_s, now_s)

        # `reduceOnly` is accepted by the server ONLY on perp IOC orders; it must
        # be ABSENT on spot ("not supported for spot markets") and perp GTC
        # (rejected by the off-chain order validator). So gate the wire field to
        # perp IOC, and reject an explicit reduce-only elsewhere rather than
        # silently dropping the caller's intent. The signed `OrderDetails.reduceOnly`
        # mirrors the wire (False when not sent) so the on-chain digest matches.
        if params.reduce_only and not is_perp_ioc:
            raise ValueError("reduce_only is only supported on perp IOC orders")
        reduce_only = bool(params.reduce_only) if is_perp_ioc else False
        reduce_only_wire: Optional[bool] = reduce_only if is_perp_ioc else None

        # `post_only` marks a maker-only order: it must REST, never cross as a
        # taker. The off-chain verifies the 14-field digest and the matching
        # engine enforces would-cross, so post_only=True travels end-to-end.
        # IOC is immediate-or-cancel (taker by nature), so post_only + IOC is
        # self-contradictory (the order could neither take nor rest) and is
        # always rejected.
        post_only = bool(params.post_only) if params.post_only is not None else False
        if post_only and is_ioc:
            raise ValueError(
                "post_only is not supported on IOC orders (IOC is taker-only; post_only requires the order to rest)"
            )

        trigger_price = Decimal(0)
        trigger_direction: Optional[TriggerDirection] = None
        if params.trigger_px is not None and params.trigger_direction is not None:
            trigger_price = Decimal(params.trigger_px)
            trigger_direction = TriggerDirection(params.trigger_direction)
            self._require_trigger_prices_valid(params.symbol, trigger_price, limit_price)
        elif params.trigger_px is not None or params.trigger_direction is not None:
            raise ValueError("a LIMIT order takes trigger_px and trigger_direction together, or neither")
        attached = self._check_attached_triggers(params.symbol, params.attached_triggers, deadline, now_s)

        # Every rejection above is unconditional, so the nonce is claimed only
        # once the request is known to be admissible.
        nonce = self._get_next_nonce()

        signature = self._signature_generator.sign_order(
            account_id=self.config.account_id,
            market_id=market_id,
            exchange_id=self.config.dex_id,
            order_type=int(OrderTypeInt.LIMIT),
            is_buy=params.is_buy,
            qty=Decimal(params.qty),
            limit_price=limit_price,
            trigger_price=trigger_price,
            time_in_force=int(time_in_force_int),
            client_order_id=client_order_id,
            reduce_only=reduce_only,
            expires_after=expires_after,
            nonce=nonce,
            deadline=deadline,
            post_only=post_only,
        )

        payload = {
            "accountId": self.config.account_id,
            "symbol": params.symbol,
            "exchangeId": self.config.dex_id,
            "isBuy": params.is_buy,
            "limitPx": _wire_price(limit_price),
            "qty": params.qty,
            "orderType": OrderType.LIMIT.value,
            "timeInForce": time_in_force.value,
            "triggerPx": _wire_price(trigger_price) if trigger_direction is not None else None,
            "triggerDirection": trigger_direction.value if trigger_direction is not None else None,
            # They close what this order opens.
            "attachedTriggers": self._sign_attached_triggers(
                attached, market_id, not params.is_buy, Decimal(params.qty), deadline
            ),
            "reduceOnly": reduce_only_wire,
            "postOnly": post_only,
            "expiresAfter": expires_after,
            "clientOrderId": (str(params.client_order_id) if params.client_order_id is not None else None),
            "signature": signature,
            "nonce": str(nonce),
            "signerWallet": self.signer_wallet_address,
            "deadline": deadline,
        }
        return _strip_absent_json_fields(payload), nonce

    async def create_limit_order(self, params: LimitOrderParameters) -> CreateOrderResponse:
        """
        Create a LIMIT order (IOC or GTC) on either spot or perp markets.

        The matching engine routes by `symbol`. `reduce_only` is perp-only
        and the API rejects it on spot. `expires_after` (order lifetime) is
        signed and enforced on-chain at fill time; it is independent from
        `deadline` (signature validity, enforced by the API at entry).

        `reduce_only` is sized against your SETTLED position, so a FILLED ack is
        not yet something you can reduce. Close a just-opened position and the
        engine may refuse it with `reduce-only order has nothing to reduce`
        (or, part-way through settling, `...would increase or flip position
        direction`) until that opening fill settles on chain — milliseconds
        locally, a chain round-trip in production. This is deliberate: crediting
        an unsettled increase would let a "close" become an open if the increase
        busts, which is the thing reduce-only exists to prevent.

        So either wait for the position to be observable — poll `positions` (or
        the position-update stream) until it reflects the opening fill — before
        sending the reduce-only close, or send a plain opposite-side order with
        `reduce_only=False`, which is admitted throughout. Do NOT blind-retry:
        the refusal is a correct verdict about a real state, not a transient
        error, and it clears when the position settles, not when you retry.

        Raises :class:`StopsUnconfirmedError` when the order was accepted and the
        answer does not confirm its `attached_triggers`.
        """
        payload, _nonce = self.build_create_limit_order_payload(params)
        response = await self.orders.create_order(create_order_request=CreateOrderRequest(**payload))
        return require_stops_placed(payload, response)

    def build_create_trigger_order_payload(self, params: TriggerOrderParameters) -> tuple[dict, int]:
        """Build the camelCase wire payload for a STOP_LOSS / TAKE_PROFIT trigger
        order and return ``(payload, nonce)``.

        Pure (no I/O). Shared verbatim by the REST sender below and the ws-exec
        transport, so both produce identical signed envelopes.
        """
        if params.trigger_type not in (OrderType.STOP_LOSS, OrderType.TAKE_PROFIT):
            raise ValueError(f"Unsupported trigger_type: {params.trigger_type}")
        if self.config.account_id is None:
            raise ValueError("Account ID is required for order signing")
        if self._signature_generator is None:
            raise ValueError("Signature generator is required for order signing")
        _require_strict_bool("is_buy", params.is_buy)
        _reject_zero_client_order_id(params.client_order_id)
        qty = _stop_qty(params.qty)

        trigger_type, order_type_int = _resolve_order_type(params.trigger_type)
        time_in_force, time_in_force_int = _resolve_time_in_force(params.time_in_force)
        market_id = self.get_market_id_from_symbol(params.symbol)

        # `deadline` is the entry-time signature-validity window; `expiresAfter`
        # is the order lifetime the signed `timeInForce` chooses. On a trigger
        # the two phases share one lifetime, so GTT carries a future expiry and
        # GTC/IOC omit it. An explicit `params.deadline` still wins.
        now_s = int(time.time())
        expires_after = params.expires_after if params.expires_after is not None else PERPETUAL_LIFETIME
        deadline = params.deadline if params.deadline is not None else _default_deadline(now_s, expires_after)
        _reject_zero_deadline(deadline)
        _require_trigger_expiry_coupling(time_in_force, expires_after, deadline)
        _require_settlement_headroom(expires_after, self._config.settlement_headroom_s, now_s)
        client_order_id = params.client_order_id if params.client_order_id is not None else 0

        # Triggers sign reduceOnly=false and omit it from JSON for every TIF.
        # Reject even an explicit False before claiming a nonce.
        if params.reduce_only is not None:
            raise ValueError("reduce_only on TP/SL trigger orders must be omitted, including False")

        limit_price = _require_price(params.limit_px, "limit_px")
        trigger_price = _require_price(params.trigger_px, "trigger_px")
        self._require_trigger_prices_valid(params.symbol, trigger_price, limit_price)
        attached = self._check_attached_triggers(params.symbol, params.attached_triggers, deadline, now_s)

        # Every rejection above is unconditional, so the nonce is claimed only
        # once the request is known to be admissible.
        nonce = self._get_next_nonce()

        signature = self._signature_generator.sign_order(
            account_id=self.config.account_id,
            market_id=market_id,
            exchange_id=self.config.dex_id,
            order_type=int(order_type_int),
            is_buy=params.is_buy,
            qty=qty,
            limit_price=limit_price,
            trigger_price=trigger_price,
            time_in_force=int(time_in_force_int),
            client_order_id=client_order_id,
            reduce_only=False,
            expires_after=expires_after,
            nonce=nonce,
            deadline=deadline,
        )

        payload = {
            "accountId": self.config.account_id,
            "symbol": params.symbol,
            "exchangeId": self.config.dex_id,
            "isBuy": params.is_buy,
            "limitPx": _wire_price(limit_price),
            "qty": params.qty,
            "triggerPx": _wire_price(trigger_price),
            "orderType": trigger_type.value,
            "timeInForce": time_in_force.value,
            # The two halves of a pair close the same position.
            "attachedTriggers": self._sign_attached_triggers(attached, market_id, params.is_buy, qty, deadline),
            "reduceOnly": None,
            "expiresAfter": expires_after,
            "clientOrderId": (str(params.client_order_id) if params.client_order_id is not None else None),
            "signature": signature,
            "nonce": str(nonce),
            "signerWallet": self.signer_wallet_address,
            "deadline": deadline,
        }
        return _strip_absent_json_fields(payload), nonce

    async def create_trigger_order(self, params: TriggerOrderParameters) -> CreateOrderResponse:
        """
        Create a STOP_LOSS or TAKE_PROFIT trigger order on a perp market.

        When the trigger price is hit, the matching engine fires a child order
        at `limit_px`, under the `time_in_force` the create chose — GTC or GTT
        rests, IOC takes or cancels. It closes `qty`, or the account's full live
        position if that is smaller or `qty` is omitted. Spot triggers are not
        supported by the API.

        Raises :class:`StopsUnconfirmedError` when the stop was accepted and the
        answer does not confirm the one it is paired with.
        """
        payload, _nonce = self.build_create_trigger_order_payload(params)
        response = await self.orders.create_order(create_order_request=CreateOrderRequest(**payload))
        return require_stops_placed(payload, response)

    def build_create_twap_order_payload(self, params: TwapOrderParameters) -> tuple[dict, int]:
        """Build the camelCase wire payload for a TWAP and return ``(payload, nonce)``.

        Pure (no I/O). Shared by the REST sender below and the ws-exec transport.
        """
        if self.config.account_id is None:
            raise ValueError("Account ID is required for order signing")
        if self._signature_generator is None:
            raise ValueError("Signature generator is required for order signing")
        market_id = self.get_market_id_from_symbol(params.symbol)
        if market_id >= _SPOT_MARKET_ID_OFFSET:
            raise ValueError(f"TWAP orders are perp-only; '{params.symbol}' is a spot market.")
        _require_strict_bool("is_buy", params.is_buy)
        _require_strict_bool("reduce_only", params.reduce_only)
        _reject_zero_client_order_id(params.client_order_id)
        qty = Decimal(params.qty)
        if qty <= 0:
            raise ValueError(f"qty must be positive (got {params.qty})")
        limit_price = _require_price(params.limit_px, "limit_px")
        _require_price_in_engine_domain("limit_px", limit_price)
        schedule = _twap_schedule(params)

        now_s = int(time.time())
        earliest_expiry = now_s + params.duration_secs + self._config.settlement_headroom_s
        expires_after = params.expires_after
        if expires_after is None:
            expires_after = earliest_expiry + TWAP_EXPIRY_SLACK_S
        elif expires_after < earliest_expiry:
            raise ValueError(
                f"expires_after={expires_after} does not cover the whole TWAP and the settlement of its last "
                f"slice (needs >= {earliest_expiry})"
            )
        deadline = params.deadline if params.deadline is not None else _default_deadline(now_s, expires_after)
        _reject_zero_deadline(deadline)
        _require_limit_expiry_coupling(TimeInForce.GTT, expires_after, deadline)

        # Every rejection above is unconditional, so the nonce is claimed only
        # once the request is known to be admissible.
        nonce = self._get_next_nonce()

        signature = self._signature_generator.sign_order(
            account_id=self.config.account_id,
            market_id=market_id,
            exchange_id=self.config.dex_id,
            order_type=int(OrderTypeInt.TWAP),
            is_buy=params.is_buy,
            qty=qty,
            limit_price=limit_price,
            trigger_price=Decimal(0),
            time_in_force=int(TimeInForceInt.GTT),
            client_order_id=params.client_order_id or 0,
            reduce_only=params.reduce_only,
            expires_after=expires_after,
            nonce=nonce,
            deadline=deadline,
        )

        payload = {
            "accountId": self.config.account_id,
            "symbol": params.symbol,
            "exchangeId": self.config.dex_id,
            "isBuy": params.is_buy,
            "limitPx": _wire_price(limit_price),
            "qty": params.qty,
            "orderType": OrderType.TWAP.value,
            "timeInForce": TimeInForce.GTT.value,
            "twap": schedule.to_dict(),
            "reduceOnly": params.reduce_only,
            "expiresAfter": expires_after,
            "clientOrderId": (str(params.client_order_id) if params.client_order_id is not None else None),
            "signature": signature,
            "nonce": str(nonce),
            "signerWallet": self.signer_wallet_address,
            "deadline": deadline,
        }
        return _strip_absent_json_fields(payload), nonce

    async def create_twap_order(self, params: TwapOrderParameters) -> CreateOrderResponse:
        """
        Create a TWAP on a perp market: one order that trades `qty` in slices.

        The response has its `order_id` and status OPEN. Follow it in
        `get_open_orders` or on the `orderChanges` stream, which sends it again
        with a higher `cum_qty` after every slice that traded. It ends FILLED, or
        CANCELLED with a `cancel_reason`: TWAP_SHORTFALL if the last slice is done
        and something is left. Stop it with `cancel_order`. It cannot be modified.
        """
        payload, _nonce = self.build_create_twap_order_payload(params)
        return await self.orders.create_order(create_order_request=CreateOrderRequest(**payload))

    def _check_attached_triggers(
        self, symbol: str, attached: Sequence[AttachedTriggerParameters], deadline: int, now_s: int
    ) -> list[_AttachedTrigger]:
        """Refuse what can be refused about attached stops, before a nonce is claimed."""
        checked = []
        for stop in attached:
            if stop.trigger_type not in (OrderType.STOP_LOSS, OrderType.TAKE_PROFIT):
                raise ValueError(f"Unsupported trigger_type: {stop.trigger_type}")
            order_type, order_type_int = _resolve_order_type(stop.trigger_type)
            time_in_force, time_in_force_int = _resolve_time_in_force(stop.time_in_force)
            expires_after = stop.expires_after if stop.expires_after is not None else PERPETUAL_LIFETIME
            _require_trigger_expiry_coupling(time_in_force, expires_after, deadline)
            _require_settlement_headroom(expires_after, self._config.settlement_headroom_s, now_s)
            trigger_price = _require_price(stop.trigger_px, "trigger_px")
            limit_price = _require_price(stop.limit_px, "limit_px")
            self._require_trigger_prices_valid(symbol, trigger_price, limit_price)
            checked.append(
                _AttachedTrigger(
                    order_type,
                    order_type_int,
                    trigger_price,
                    limit_price,
                    time_in_force,
                    time_in_force_int,
                    expires_after,
                )
            )
        return checked

    def _sign_attached_triggers(
        self, attached: Sequence[_AttachedTrigger], market_id: int, is_buy: bool, qty: Decimal, deadline: int
    ) -> Optional[list[dict]]:
        """Sign each attached stop as the order it is, and return their wire form.

        Call it after the order they come with has claimed its nonce: each nonce must
        be above the one before it.
        """
        if self.config.account_id is None or self._signature_generator is None:
            raise ValueError("Account ID and signature generator are required for order signing")
        signed = []
        for stop in attached:
            nonce = self._get_next_nonce()
            signature = self._signature_generator.sign_order(
                account_id=self.config.account_id,
                market_id=market_id,
                exchange_id=self.config.dex_id,
                order_type=int(stop.order_type_int),
                is_buy=is_buy,
                qty=qty,
                limit_price=stop.limit_price,
                trigger_price=stop.trigger_price,
                time_in_force=int(stop.time_in_force_int),
                client_order_id=0,
                reduce_only=False,
                expires_after=stop.expires_after,
                nonce=nonce,
                deadline=deadline,
            )
            signed.append(
                _strip_absent_json_fields(
                    {
                        "orderType": stop.order_type.value,
                        "triggerPx": _wire_price(stop.trigger_price),
                        "limitPx": _wire_price(stop.limit_price),
                        "timeInForce": stop.time_in_force.value,
                        "expiresAfter": stop.expires_after,
                        "nonce": str(nonce),
                        "signature": signature,
                    }
                )
            )
        return signed or None

    async def cancel_order(
        self,
        symbol: str,
        account_id: Optional[int] = None,
        order_id: Optional[str] = None,
        client_order_id: Optional[int] = None,
    ) -> CancelOrderResponse:
        """
        Cancel a single open order. Provide `order_id`, or a non-zero
        `client_order_id` when `order_id` is absent. Works on both spot
        and perp markets.

        Precedence note: the off-chain matching-engine controller accepts
        both fields and prefers `order_id` as the canonical identifier
        (falling back to `client_order_id` only when `order_id` is absent).
        The OpenAPI docstring on ``CancelOrderRequest.orderId`` historically
        says "not both", but that's a recommended client contract — the server
        tolerates both and resolves deterministically. We therefore only
        enforce "at least one" here, matching the on-the-wire behaviour rather
        than the stricter docstring.
        """
        payload = self.build_cancel_order_payload(
            symbol=symbol,
            account_id=account_id,
            order_id=order_id,
            client_order_id=client_order_id,
        )
        return await self.orders.cancel_order(CancelOrderRequest(**payload))

    def build_cancel_order_payload(
        self,
        symbol: Optional[str] = None,
        account_id: Optional[int] = None,
        order_id: Optional[str] = None,
        client_order_id: Optional[int] = None,
    ) -> dict:
        """Build the camelCase wire payload for a cancelOrder request.

        Pure (no I/O). Shared by the REST sender above and the ws-exec
        transport. Same arg semantics as :meth:`cancel_order`.

        `symbol` is typed Optional only to match the ws-exec client's
        forwarding signature; it is required in practice (the cancel
        EIP-712 envelope signs the resolved marketId), so a missing symbol
        raises rather than silently producing an unsigned-for-market cancel.
        """
        if not symbol:
            raise ValueError("symbol is required to cancel an order")
        if order_id is None and client_order_id is None:
            raise ValueError("Provide either order_id or client_order_id")
        _reject_zero_client_order_id(client_order_id)

        resolved_account_id = account_id if account_id is not None else self.config.account_id
        if resolved_account_id is None:
            raise ValueError("account_id is required (pass it or set in config)")
        if self._signature_generator is None:
            raise ValueError("Signature generator is required for order signing")

        market_id = self.get_market_id_from_symbol(symbol)
        nonce = self._get_next_nonce()
        deadline = int(time.time()) + DEFAULT_DEADLINE_S

        order_id_int = int(order_id) if order_id is not None else 0
        client_order_id_int = client_order_id if client_order_id is not None else 0

        signature = self._signature_generator.sign_cancel_order(
            account_id=resolved_account_id,
            market_id=market_id,
            order_id=order_id_int,
            client_order_id=client_order_id_int,
            nonce=nonce,
            deadline=deadline,
        )

        return _strip_absent_json_fields(
            {
                "symbol": symbol,
                "accountId": resolved_account_id,
                "orderId": order_id,
                "clientOrderId": (str(client_order_id) if client_order_id is not None else None),
                "signature": signature,
                "nonce": str(nonce),
                "deadline": deadline,
            }
        )

    async def mass_cancel(
        self,
        symbol: Optional[str] = None,
        account_id: Optional[int] = None,
    ) -> MassCancelResponse:
        """
        Cancel all open orders for an account, optionally filtered by
        market. Works on both spot and perp markets. Pass `symbol=None` to
        cancel across all markets the account has orders in.
        """
        payload = self.build_mass_cancel_payload(symbol=symbol, account_id=account_id)
        return await self.orders.cancel_all(MassCancelRequest(**payload))

    def build_mass_cancel_payload(
        self,
        symbol: Optional[str] = None,
        account_id: Optional[int] = None,
    ) -> dict:
        """Build the camelCase wire payload for a cancelAll (mass-cancel) request.

        Pure (no I/O). Shared by the REST sender above and the ws-exec
        transport. Pass ``symbol=None`` to cancel across all markets.
        """
        resolved_account_id = account_id if account_id is not None else self.config.account_id
        if resolved_account_id is None:
            raise ValueError("account_id is required (pass it or set in config)")
        if self._signature_generator is None:
            raise ValueError("Signature generator is required for order signing")

        market_id = self.get_market_id_from_symbol(symbol) if symbol is not None else 0
        nonce = self._get_next_nonce()
        deadline = int(time.time()) + DEFAULT_DEADLINE_S

        signature = self._signature_generator.sign_mass_cancel(
            account_id=resolved_account_id,
            market_id=market_id,
            nonce=nonce,
            deadline=deadline,
        )

        return {
            "accountId": resolved_account_id,
            "symbol": symbol,
            "signature": signature,
            "nonce": str(nonce),
            "deadline": deadline,
        }

    async def cancel_all_after(
        self,
        timeout_ms: int,
        account_id: Optional[int] = None,
        deadline: Optional[int] = None,
        nonce: Optional[int] = None,
    ) -> CancelAllAfterResponse:
        """
        Arm, refresh, or disarm the account-wide cancel-all-after countdown
        (dead-man's-switch). While armed, all of the account's open orders are
        mass-cancelled unless the countdown is refreshed with another call
        before `timeout_ms` elapses. `timeout_ms=0` disarms; non-zero values
        must be within [5000, 60000] ms. Each call replaces the countdown.
        Refresh is explicit only — order entry, ping/pong, and connection
        close neither refresh nor trigger it.
        """
        payload = self.build_cancel_all_after_payload(
            timeout_ms=timeout_ms,
            account_id=account_id,
            deadline=deadline,
            nonce=nonce,
        )
        return await self.orders.cancel_all_after(CancelAllAfterRequest(**payload))

    def build_cancel_all_after_payload(
        self,
        timeout_ms: int,
        account_id: Optional[int] = None,
        deadline: Optional[int] = None,
        nonce: Optional[int] = None,
    ) -> dict:
        """Build the camelCase wire payload for a cancelAllAfter request.

        Pure (no I/O). Shared by the REST sender above and the ws-exec
        transport. Same arg semantics as :meth:`cancel_all_after`.
        """
        if timeout_ms != CANCEL_ALL_AFTER_DISARM_MS and not (
            CANCEL_ALL_AFTER_MIN_TIMEOUT_MS <= timeout_ms <= CANCEL_ALL_AFTER_MAX_TIMEOUT_MS
        ):
            raise ValueError(
                f"timeout_ms must be {CANCEL_ALL_AFTER_DISARM_MS} (disarm) or within "
                f"[{CANCEL_ALL_AFTER_MIN_TIMEOUT_MS}, {CANCEL_ALL_AFTER_MAX_TIMEOUT_MS}] ms (got {timeout_ms})"
            )

        resolved_account_id = account_id if account_id is not None else self.config.account_id
        if resolved_account_id is None:
            raise ValueError("account_id is required (pass it or set in config)")
        if self._signature_generator is None:
            raise ValueError("Signature generator is required for signing")

        resolved_nonce = nonce if nonce is not None else self._get_next_nonce()
        resolved_deadline = deadline if deadline is not None else int(time.time()) + DEFAULT_DEADLINE_S

        signature = self._signature_generator.sign_cancel_all_after(
            account_id=resolved_account_id,
            timeout_ms=timeout_ms,
            nonce=resolved_nonce,
            deadline=resolved_deadline,
        )

        return {
            "accountId": resolved_account_id,
            "timeoutMs": timeout_ms,
            "signature": signature,
            "nonce": str(resolved_nonce),
            "signerWallet": self.signer_wallet_address,
            "deadline": resolved_deadline,
        }

    async def modify_order(self, params: ModifyOrderParameters) -> ModifyOrderResponse:
        """
        Modify a resting order in place on either spot or perp markets. The
        order keeps its `orderId` and, if it has one, its `clientOrderId`.
        Target by `order_id` or `client_order_id`; when `order_id` is present,
        `client_order_id` restates the resting order's non-zero client id for
        the signature, and is omitted when the resting order has none. The
        modifiable fields (`limit_px`, `qty`, `post_only`, `expires_after`, and
        `trigger_px` for trigger orders) all carry the complete post-modify
        state; the immutables (`is_buy`, `order_type`, `time_in_force`,
        `reduce_only`, `client_order_id`) must restate the resting order's
        values. `order_type` defaults to LIMIT; a STOP_LOSS/TAKE_PROFIT modify
        reprices a trigger and requires `trigger_px`. A LIMIT modify carries
        `trigger_px` only while the order still waits for it.
        Triggers omit both Boolean flags from JSON; the signer reconstructs
        them as False. All signed fields still go into the fresh EIP-712
        signature over the full post-modify state.
        """
        payload, _nonce = self.build_modify_order_payload(params)
        # oneOf models use an actual_instance wrapper. Passing payload as
        # kwargs to that wrapper silently constructs an empty request.
        request_type = LimitModifyOrderRequest if payload["orderType"] == "LIMIT" else TriggerModifyOrderRequest
        return await self.orders.modify_order(ModifyOrderRequest(request_type(**payload)))

    def build_modify_order_payload(self, params: ModifyOrderParameters) -> tuple[dict, int]:
        """Build the camelCase wire payload for a modifyOrder request and
        return ``(payload, nonce)``.

        Pure (no I/O). Shared by the REST sender above and the ws-exec
        transport. Signs the same 14-field `OrderDetails` envelope as
        createOrder, over the full post-modify order state.
        """
        has_order_id = params.order_id is not None
        has_client_order_id = params.client_order_id is not None
        if not has_order_id and not has_client_order_id:
            raise ValueError("Provide order_id or client_order_id")
        _require_strict_bool("is_buy", params.is_buy)
        _reject_zero_client_order_id(params.client_order_id)
        if self.config.account_id is None:
            raise ValueError("Account ID is required for order signing")
        if self._signature_generator is None:
            raise ValueError("Signature generator is required for order signing")

        market_id = self.get_market_id_from_symbol(params.symbol)
        order_type, order_type_int = _resolve_order_type(params.order_type)
        if order_type == OrderType.TWAP:
            raise ValueError("a TWAP cannot be modified: cancel it and place a new one")
        time_in_force, time_in_force_int = _resolve_time_in_force(params.time_in_force)
        is_trigger = order_type in (OrderType.STOP_LOSS, OrderType.TAKE_PROFIT)
        limit_price = _require_price(params.limit_px, "limit_px")

        # TIF <-> expiresAfter coupling, checked against the RESTING order's
        # immutable TIF (a modify cannot change TIF — the caller passes the
        # resting order's TIF). GTC and IOC omit expiry; GTT must expire after
        # the deadline.
        now_s = int(time.time())
        expires_after = params.expires_after or 0
        deadline = params.deadline if params.deadline is not None else _default_deadline(now_s, expires_after)
        _reject_zero_deadline(deadline)
        if is_trigger:
            # Fixed Boolean flags are absent from trigger JSON and signed false.
            # Reject explicit fields before claiming a nonce.
            if params.post_only is not None:
                raise ValueError("post_only on TP/SL trigger orders must be omitted, including False")
            if params.reduce_only is not None:
                raise ValueError("reduce_only on TP/SL trigger orders must be omitted, including False")
            _require_trigger_expiry_coupling(time_in_force, expires_after, deadline, on_modify=True)
        else:
            _require_strict_bool("post_only", params.post_only)
            _require_limit_expiry_coupling(time_in_force, expires_after, deadline)
            # Only a resting or waiting order can be modified, and neither of these
            # shapes ever rests: reduce-only is perp-IOC-only, and IOC is cancelled
            # the moment it stops matching. Both cost a nonce for a guaranteed
            # server rejection, exactly like the trigger-arm guards above.
            if params.reduce_only:
                raise ValueError("reduce_only is not supported on a modify; no resting order is reduce-only")
            if time_in_force == TimeInForce.IOC and params.trigger_px is None:
                raise ValueError("IOC orders never rest, so there is no resting IOC order to modify")
        _require_settlement_headroom(expires_after, self._config.settlement_headroom_s, now_s)

        # Single-field contract: client_order_id is both the lookup key
        # when order_id is absent and the restated immutable signed into
        # OrderDetails.clientOrderId. With order_id targeting, omit it for a
        # no-tag resting order.
        signed_client_order_id = params.client_order_id or 0

        # A stop needs its trigger_px and may do without a qty; a LIMIT needs its
        # qty, and has a trigger_px only while it waits for one.
        if is_trigger:
            signed_qty = _stop_qty(params.qty)
            if params.trigger_px is None:
                raise ValueError("trigger_px is required when modifying a STOP_LOSS/TAKE_PROFIT trigger order")
        else:
            if params.qty is None:
                raise ValueError("qty is required when modifying a LIMIT order")
            signed_qty = Decimal(params.qty)
        trigger_price = Decimal(0)
        if params.trigger_px is not None:
            trigger_price = Decimal(params.trigger_px)
            # The venue re-checks the post-modify pair of prices against the band
            # exactly as at creation.
            self._require_trigger_prices_valid(params.symbol, trigger_price, limit_price)

        # Every rejection above is unconditional, so the nonce is claimed only
        # once the request is known to be admissible.
        nonce = params.nonce if params.nonce is not None else self._get_next_nonce()

        signature = self._signature_generator.sign_order(
            account_id=self.config.account_id,
            market_id=market_id,
            exchange_id=self.config.dex_id,
            order_type=int(order_type_int),
            is_buy=params.is_buy,
            qty=signed_qty,
            limit_price=limit_price,
            trigger_price=trigger_price,
            time_in_force=int(time_in_force_int),
            client_order_id=signed_client_order_id,
            reduce_only=False if is_trigger else bool(params.reduce_only),
            expires_after=expires_after,
            nonce=nonce,
            deadline=deadline,
            post_only=False if is_trigger else bool(params.post_only),
        )

        payload = {
            "orderId": str(params.order_id) if params.order_id is not None else None,
            "symbol": params.symbol,
            "accountId": self.config.account_id,
            # Restated immutables (full-restate): the request carries every signed
            # OrderDetails field. The ME verifies each equals the resting order
            # (else MODIFY_IMMUTABLE_MISMATCH). orderType defaults to LIMIT; a
            # trigger reprice restates STOP_LOSS/TAKE_PROFIT.
            "exchangeId": self.config.dex_id,
            "isBuy": params.is_buy,
            "orderType": order_type.value,
            "timeInForce": time_in_force.value,
            "triggerPx": _wire_price(trigger_price) if params.trigger_px is not None else None,
            "reduceOnly": None if is_trigger else bool(params.reduce_only),
            "limitPx": _wire_price(limit_price),
            "qty": params.qty,
            "postOnly": None if is_trigger else params.post_only,
            "expiresAfter": expires_after,
            "signature": signature,
            "nonce": str(nonce),
            "signerWallet": self.signer_wallet_address,
            "deadline": deadline,
        }
        if params.client_order_id is not None:
            payload["clientOrderId"] = str(params.client_order_id)
        return _strip_absent_json_fields(payload), nonce

    async def update_leverage(
        self,
        symbol: str,
        leverage: LeverageInput,
        account_id: Optional[int] = None,
        deadline: Optional[int] = None,
    ) -> UpdateLeverageResponse:
        """Set an account's leverage on one perp market (POST /v2/updateLeverage).

        ``leverage`` is from 1 to the market's ``maxLeverage`` with at most two
        decimal places, such as ``"5.34"``; ``maxLeverage`` removes the setting.
        Pass it as an ``int``, a ``str`` (``"5.34"``; no sign, exponent or
        leading zero) or a ``decimal.Decimal``; a ``float`` is refused, since its binary value is
        not the decimal written and the signed value must be exact. It is sent
        as the canonical decimal string (``"5.30"`` goes as ``"5.3"``).
        Leverage sets only the account's initial margin requirement on that
        market. Read settings back with :meth:`get_leverages`.

        The market definition is fetched on every call, not taken from the
        ``start()`` cache: the signature covers a risk value derived from the
        market's current ``imMultiplier`` and ``maxLeverage``, and the server
        derives it from its own current values, so a stale definition signs a
        value the server rejects as UNAUTHORIZED_SIGNATURE_ERROR. ``start()`` is
        therefore not required.

        ``account_id`` defaults to the configured account. ``deadline`` defaults
        to now + 60 s and may be at most 300 s ahead.

        The signed payload carries no nonce and does not touch the order-nonce
        counter. It is valid until its ``deadline``, and a signed update is
        attempted at most once: resending one the API has already attempted
        returns ``LEVERAGE_UPDATE_ALREADY_SUBMITTED_ERROR``, whether or not it
        took effect. Signing is deterministic,
        so two calls for the same account, market and leverage within the same
        second sign the same payload; pass a later ``deadline`` to send the same
        update again. The signed value comes from the market's current
        ``imMultiplier`` and ``maxLeverage``, so if either changes between two
        calls the second signs a different value (the one the server now
        derives), even with the same ``deadline``: after ``maxLeverage`` rises
        from 25 to 50, ``25`` is a 25x setting, no longer the reset.

        The API responds once the update has taken effect (allow up to 60 s),
        with its ``txHash`` and the ``leverage`` now set, as the API's decimal
        string (``"5.34"``). Rejections raise
        ``sdk.open_api.exceptions.BadRequestException`` whose ``data`` is a
        ``RequestError``; branch on ``data.error`` (``RequestErrorCode``), in
        particular:

        - ``LEVERAGE_UPDATE_IN_PROGRESS_ERROR``: another leverage update for the
          account is still being applied. Call again after a short wait: with
          the ``deadline`` you passed, or without one (a new deadline is signed).
        - ``LEVERAGE_UPDATE_ALREADY_SUBMITTED_ERROR``: the API has already
          attempted this signed update; it may or may not have taken effect
          (for example, it may have been refused for margin). Check
          :meth:`get_leverages` for the result; to try again, call with a later
          ``deadline`` or none.
        - ``SERVICE_UNAVAILABLE_ERROR``: retry after backing off; unlike an
          order, there is no nonce to refresh.
        - ``ORDER_OUTCOME_UNKNOWN_ERROR``: the update may have been applied.
          Check :meth:`get_leverages` before signing another.
        - ``ACCOUNT_BELOW_INITIAL_MARGIN_ERROR``: lowering leverage would take
          the account below its initial margin requirement; refused.
        - ``LEVERAGE_NOT_ALLOWED_ERROR``: the account or market cannot take
          this leverage setting.
        - ``UPDATE_LEVERAGE_OTHER_ERROR``: rejected for another reason.
        """
        # Resolve the account before the first await, so a change to
        # ``config.account_id`` while the market definition is fetched cannot
        # move this update to another account.
        resolved_account_id = account_id if account_id is not None else self.config.account_id
        if resolved_account_id is None:
            raise ValueError("account_id is required (pass it or set in config)")
        market = await self._fetch_perp_market_definition(symbol)
        payload = self.build_update_leverage_payload(
            market, leverage, account_id=resolved_account_id, deadline=deadline
        )
        return await self.orders.update_leverage(UpdateLeverageRequest(**payload))

    def build_update_leverage_payload(
        self,
        market: MarketDefinition,
        leverage: LeverageInput,
        account_id: Optional[int] = None,
        deadline: Optional[int] = None,
    ) -> dict:
        """Build the camelCase wire payload for an updateLeverage request.

        Pure (no I/O). ``market`` is the perp market's current definition from
        GET /perpMarketDefinitions; it supplies ``marketId``, ``maxLeverage`` and
        the exact ``imMultiplier`` the signed ``customRisk`` is computed from:
        ``ceil(10**58 / (imMultiplierE18**2 * (100 * leverage)**2))`` in integers,
        ``0`` at ``maxLeverage``. Same arg semantics as :meth:`update_leverage`;
        a leverage that is a float, a string with a leading zero, has more than
        two decimal places or lies outside ``[1, maxLeverage]`` raises
        ``ValueError`` before signing.
        """
        resolved_account_id = account_id if account_id is not None else self.config.account_id
        if resolved_account_id is None:
            raise ValueError("account_id is required (pass it or set in config)")
        if self._signature_generator is None:
            raise ValueError("Signature generator is required for signing")

        custom_risk = custom_risk_for_leverage_setting(
            leverage, parse_im_multiplier(market.im_multiplier), market.max_leverage
        )

        now_s = int(time.time())
        resolved_deadline = deadline if deadline is not None else now_s + DEFAULT_DEADLINE_S
        _require_update_leverage_deadline(resolved_deadline, now_s)

        signature = self._signature_generator.sign_set_account_market_custom_risk(
            account_id=resolved_account_id,
            market_id=market.market_id,
            custom_risk=custom_risk,
            deadline=resolved_deadline,
        )

        return {
            "accountId": resolved_account_id,
            "symbol": market.symbol,
            "leverage": canonical_leverage(leverage),
            "deadline": resolved_deadline,
            "signature": signature,
            "signerWallet": self.signer_wallet_address,
        }

    async def _fetch_perp_market_definition(self, symbol: str) -> MarketDefinition:
        """Fetch one perp market's current definition from GET /perpMarketDefinitions."""
        definitions: list[MarketDefinition] = await self.reference.get_perp_market_definitions()
        for market in definitions:
            if market.symbol == symbol:
                return market
        available = sorted(market.symbol for market in definitions)
        raise ValueError(f"'{symbol}' is not a perp market; leverage is set per perp market. Available: {available}")

    async def get_leverages(
        self,
        account_id: Optional[int] = None,
        wallet_address: Optional[str] = None,
    ) -> list[WalletLeverage]:
        """Get the leverage settings of the wallet's perp accounts
        (GET /v2/wallet/{address}/leverages), ordered by account ID, then symbol.

        One row per account and market with a setting; ``leverage`` is the
        setting as a decimal string with at most two decimal places (``"5.34"``),
        capped at the market's current ``maxLeverage``. A market without
        a row uses its ``maxLeverage``. Pass ``account_id`` to select one
        account; one the wallet does not own returns an empty list.
        ``wallet_address`` defaults to the owner wallet.
        """
        wallet = wallet_address or self.owner_wallet_address
        if not wallet:
            raise ValueError("No wallet address available.")
        return await self.wallet.get_wallet_leverages(address=wallet, account_id=account_id)

    async def get_positions(self, wallet_address: Optional[str] = None) -> list[Position]:
        wallet = wallet_address or self.owner_wallet_address
        if not wallet:
            raise ValueError("No wallet address available.")
        return await self.wallet.get_wallet_positions(address=wallet)

    async def get_open_orders(self) -> list[Order]:
        wallet = self.owner_wallet_address
        if not wallet:
            raise ValueError("No wallet address available.")
        return await self.wallet.get_wallet_open_orders(address=wallet)

    async def get_order_history(
        self,
        wallet_address: Optional[str] = None,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
    ) -> OrderHistoryList:
        wallet = wallet_address or self.owner_wallet_address
        if not wallet:
            raise ValueError("No wallet address available.")
        return await self.wallet.get_wallet_order_history(
            address=wallet,
            start_time=start_time,
            end_time=end_time,
        )

    async def get_configuration(self) -> WalletConfiguration:
        wallet = self.owner_wallet_address
        if not wallet:
            raise ValueError("No wallet address available.")
        return await self.wallet.get_wallet_configuration(address=wallet)

    async def get_perp_executions(self) -> PerpExecutionList:
        wallet = self.owner_wallet_address
        if not wallet:
            raise ValueError("No wallet address available.")
        return await self.wallet.get_wallet_perp_executions(address=wallet)

    async def get_accounts(self) -> list[Account]:
        wallet = self.owner_wallet_address
        if not wallet:
            raise ValueError("No wallet address available.")
        return await self.wallet.get_wallet_accounts(address=wallet)

    async def get_account_balances(self) -> list[AccountBalance]:
        wallet = self.owner_wallet_address
        if not wallet:
            raise ValueError("No wallet address available.")
        return await self.wallet.get_wallet_account_balances(address=wallet)

    async def get_spot_executions(self) -> SpotExecutionList:
        wallet = self.owner_wallet_address
        if not wallet:
            raise ValueError("No wallet address available.")
        return await self.wallet.get_wallet_spot_executions(address=wallet)

    async def get_execution_busts(self) -> ExecutionBustList:
        """Get execution busts (failed fills) across spot and perp markets
        for the owner wallet."""
        wallet = self.owner_wallet_address
        if not wallet:
            raise ValueError("No wallet address available.")
        return await self.wallet.get_wallet_execution_busts(address=wallet)

    async def get_transfers(
        self,
        *,
        limit: int | None = None,
        cursor: str | None = None,
        start_time: int | None = None,
        end_time: int | None = None,
        types: list[TransferType] | None = None,
    ) -> TransferList:
        """Get the owner wallet's transfer history (account ledger).

        One entry per account side of every on-chain transfer leg — deposits,
        withdrawals, transfers, pool stakes, spot trades, auto-exchanges, perp
        fees and rebates, liquidation penalties — newest first, signed from the
        account's point of view. Net deposits only: realized PnL and funding
        never appear. Page with ``cursor=result.meta.next_cursor``; ``types``
        filters on ``TransferType`` labels. Zero-amount legs are never returned.
        """
        wallet = self.owner_wallet_address
        if not wallet:
            raise ValueError("No wallet address available.")
        if types is not None and TransferType.UNKNOWN in types:
            # UNKNOWN is the SDK's sentinel for a label it does not know yet
            # (the enum is open); it is not a type the server accepts.
            raise ValueError("TransferType.UNKNOWN cannot be used as a filter.")
        return await self.wallet.get_wallet_transfers(
            address=wallet,
            limit=limit,
            cursor=cursor,
            start_time=start_time,
            end_time=end_time,
            type=types,
        )

    async def close(self) -> None:
        if hasattr(self._api_client, "rest_client") and self._api_client.rest_client:
            await self._api_client.rest_client.close()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()
