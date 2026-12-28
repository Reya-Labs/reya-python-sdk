from typing import Optional

from collections.abc import Sequence
from dataclasses import dataclass

from sdk.open_api.models.order_type import OrderType
from sdk.open_api.models.time_in_force import TimeInForce
from sdk.open_api.models.trigger_direction import TriggerDirection


@dataclass(frozen=True)
class AttachedTriggerParameters:
    """A STOP_LOSS or TAKE_PROFIT placed together with another order.

    On a LIMIT it closes what that order fills: it waits until the order has
    filled something, and is cancelled if it never does. On a STOP_LOSS /
    TAKE_PROFIT it is the other half of a pair. A stop that fires and rests does
    not cancel its pair, so follow each order ID to its own end: see POST
    /v2/createOrder in the API reference, Paired stops. Its `qty`, market and
    `deadline` are those of the order it comes with, and its side follows from that
    order: the opposite one on a LIMIT, the same one in a pair. It has a nonce and a
    signature of its own.

    The fields mean what they mean on :class:`TriggerOrderParameters`.
    """

    trigger_type: OrderType
    trigger_px: str
    limit_px: str
    time_in_force: TimeInForce
    expires_after: Optional[int] = None


@dataclass(frozen=True)
class LimitOrderParameters:
    """Parameters for a LIMIT order on either spot or perp markets.

    With `trigger_px` and `trigger_direction` (perp only) the order waits until
    the mark price has risen to `trigger_px` (ABOVE) or fallen to it (BELOW), and
    is an ordinary order from then on.

    `attached_triggers` (perp only) are a stop-loss and / or a take-profit for
    what the order fills. The API takes all of them with the order, or nothing.
    """

    symbol: str
    is_buy: bool
    limit_px: str
    qty: str
    time_in_force: TimeInForce
    reduce_only: Optional[bool] = None
    # Maker-only intent: the order must rest, never cross as a taker. Valid on
    # GTC; rejected on IOC (immediate-or-cancel is taker-only). Maps to on-chain
    # `OrderDetails.postOnly`. None == not requested (treated as False).
    post_only: Optional[bool] = None
    expires_after: Optional[int] = None
    client_order_id: Optional[int] = None
    deadline: Optional[int] = None
    trigger_px: Optional[str] = None
    trigger_direction: Optional[TriggerDirection] = None
    attached_triggers: Sequence[AttachedTriggerParameters] = ()


@dataclass(frozen=True)
class ModifyOrderParameters:
    """Parameters for modifying a resting order in place (spot or perp).

    Target by `order_id` or `client_order_id`. When targeting by `order_id`,
    pass `client_order_id` too if the resting order has a non-zero client id;
    omit it when the resting order has none. The modifiable fields — `limit_px`, `qty`, `post_only`,
    `expires_after`, and `trigger_px` for trigger orders — carry the COMPLETE
    post-modify state (no omitted-means-inherited shorthand). `qty` is the TOTAL
    order quantity, not the remaining, and must exceed the filled amount.

    The EIP-712 signature covers the full post-modify state: the modifiable
    fields at their new values plus the immutables restated from the resting
    order — `is_buy` (quantity sign), `order_type` (the resting order's type),
    `time_in_force` (the resting order's TIF), `reduce_only`, and the resting
    order's client id (via `client_order_id`) signed into
    `OrderDetails.clientOrderId`. `order_type` defaults to LIMIT; a STOP_LOSS /
    TAKE_PROFIT modify reprices a trigger order and requires `trigger_px`. A LIMIT
    modify carries `trigger_px` only while the order still waits for it.

    `qty` is REQUIRED for a LIMIT modify. For a STOP_LOSS / TAKE_PROFIT it follows
    the create: omit it if the stop was placed without one, otherwise send the
    same or a new one. A stop cannot gain or lose its `qty`.

    For trigger modifies, pass `post_only=None` and leave `reduce_only` unset
    (or None). Both JSON fields are omitted and signed as False; explicit False
    is rejected. LIMIT modifies require `post_only`
    and default `reduce_only` to False.

    On a trigger modify only `limit_px`, `trigger_px` and the `qty` of a stop that
    has one can change; `time_in_force` and `expires_after` are restated immutables, so changing the fired child's
    TIF or the shared expiry means cancelling the trigger and creating a new one.
    """

    symbol: str
    is_buy: bool
    limit_px: str
    qty: Optional[str]
    post_only: Optional[bool]
    expires_after: Optional[int]
    time_in_force: TimeInForce
    order_id: Optional[int] = None
    client_order_id: Optional[int] = None
    trigger_px: Optional[str] = None
    reduce_only: Optional[bool] = None
    deadline: Optional[int] = None
    nonce: Optional[int] = None
    order_type: OrderType = OrderType.LIMIT


@dataclass(frozen=True)
class TriggerOrderParameters:
    """Parameters for a STOP_LOSS or TAKE_PROFIT trigger order on a perp market.

    Without `qty` the stop protects the whole position: it signs
    `OrderDetails.quantity = ±int256.max` (the full-position sentinel; sign
    carries the close side per reya-network #738) and closes whatever the position
    is when it fires. With `qty` it signs ±`qty` and closes at most that much. An
    account may hold one stop-loss and one take-profit without `qty` per market,
    and several with one.

    `attached_triggers` takes the other half of a pair, e.g. the take-profit of
    this stop-loss.

    `limit_px` is the worst-acceptable execution price of the child the trigger
    fires into — not a pad on `trigger_px`. It is REQUIRED: the venue enforces a
    per-market band, `|limit_px - trigger_px| <= trigger_px * band`, so there is
    no price that "always executes". The band is a matching-engine setting and
    is not published, so a limit outside it comes back as
    TRIGGER_LIMIT_OUTSIDE_BAND_ERROR rather than being caught locally.

    `time_in_force` is what the stop BECOMES when it fires: the fired child rests
    as GTC, rests-with-expiry as GTT, or takes-or-cancels as IOC. GTT requires a
    future `expires_after` — one deadline covering both the armed trigger's
    lifetime and the fired child's settlement — while GTC and IOC must omit it.

    `is_buy` is the side the stop CLOSES with, not the side of the position it
    protects — it is the sole input to the signed sentinel's sign, and the SDK
    never reads your position, so it cannot catch an inverted value. Protecting a
    LONG means selling to close (`is_buy=False`); protecting a SHORT means buying
    to close (`is_buy=True`). Together with `trigger_type` it also fixes the
    crossing direction (a trigger fires on a RISE exactly when `is_buy` and
    "is a STOP_LOSS" agree), so an inverted `is_buy` arms a stop that fires the
    wrong way AND closes the wrong way.
    """

    symbol: str
    is_buy: bool
    trigger_px: str
    trigger_type: OrderType
    limit_px: str
    time_in_force: TimeInForce
    expires_after: Optional[int] = None
    qty: Optional[str] = None
    reduce_only: Optional[bool] = None
    client_order_id: Optional[int] = None
    deadline: Optional[int] = None
    attached_triggers: Sequence[AttachedTriggerParameters] = ()


@dataclass(frozen=True)
class TwapOrderParameters:
    """Parameters for a TWAP on a perp market: `qty` in slices over time.

    `duration_secs / interval_secs` slices (at least 2, a whole number), the first
    at once. Each takes what the book offers within `slippage_bps` of the mark
    price of that moment, and never at a price worse than `limit_px`. What a slice
    does not fill is spread over the ones after it, up to 3 times their normal
    size, so a TWAP can end short of `qty`.

    It is one order with one signature: `qty` is the signed total and `limit_px`
    the worst price of the whole run. The schedule is not signed. `expires_after`
    must cover the run and the settlement of its last slice; without one the client
    signs an expiry with a few minutes to spare.

    `reduce_only` has no default: say whether it may open a position. If it may
    not, the TWAP ends when the position is closed or reversed.

    `slippage_bps` (1 to 300) and `randomize` (each slice but the last up to 20%
    smaller or larger) are left to the API when they are omitted: 50 and False.
    """

    symbol: str
    is_buy: bool
    qty: str
    limit_px: str
    duration_secs: int
    interval_secs: int
    reduce_only: bool
    slippage_bps: Optional[int] = None
    randomize: Optional[bool] = None
    expires_after: Optional[int] = None
    client_order_id: Optional[int] = None
    deadline: Optional[int] = None
