from __future__ import annotations
from typing import Any, Dict, Optional
from pydantic import model_serializer, model_validator, BaseModel, Field
from sdk.async_api.side import Side
from sdk.async_api.order_type import OrderType
from sdk.async_api.trigger_direction import TriggerDirection
from sdk.async_api.twap_schedule import TwapSchedule
from sdk.async_api.time_in_force import TimeInForce
from sdk.async_api.post_only_mode import PostOnlyMode
from sdk.async_api.order_status import OrderStatus
from sdk.async_api.cancel_reason import CancelReason
class Order(BaseModel): 
  exchange_id: int = Field(alias='''exchangeId''')
  symbol: str = Field(description='''Trading symbol (e.g., BTCRUSDPERP, WETHRUSD)''')
  account_id: int = Field(alias='''accountId''')
  order_id: str = Field(alias='''orderId''')
  sequence_number: Optional[int] = Field(default=None, alias='''sequenceNumber''')
  client_order_id: Optional[str] = Field(description='''Client-provided order ID, as a decimal string (`uint64`). Present when the order has a non-zero client id; omitted otherwise.''', default=None, alias='''clientOrderId''')
  qty: Optional[str] = Field(default=None)
  exec_qty: Optional[str] = Field(default=None, alias='''execQty''')
  cum_qty: Optional[str] = Field(default=None, alias='''cumQty''')
  avg_fill_px: Optional[str] = Field(default=None, alias='''avgFillPx''')
  first_fill_id: Optional[str] = Field(description='''Identifier of the first fill this update represents. Together with fillCount it identifies the fills as a contiguous ID range [firstFillId, firstFillId + fillCount - 1]. For a taker update, the first fill of its matching round; for a maker update, its single fill. Present only on fill updates; absent for non-fill updates and resting-order snapshots.''', default=None, alias='''firstFillId''')
  fill_count: Optional[int] = Field(default=None, alias='''fillCount''')
  side: Side = Field(description='''Order side (B = Buy/Bid, A = Ask/Sell)''')
  limit_px: str = Field(alias='''limitPx''')
  signed_limit_px: Optional[str] = Field(default=None, alias='''signedLimitPx''')
  order_type: OrderType = Field(description='''Order type aligned with the on-chain `OrderDetails.orderType` enum: LIMIT (0) = limit order, STOP_LOSS (1) = stop-loss trigger order, TAKE_PROFIT (2) = take-profit trigger order, TWAP (3) = order worked off in slices over time.''', alias='''orderType''')
  trigger_px: Optional[str] = Field(default=None, alias='''triggerPx''')
  trigger_direction: Optional[TriggerDirection] = Field(description='''Which way the mark price must move to release a trigger order: `ABOVE` when it rises to `triggerPx`, `BELOW` when it falls to it. See POST /v2/createOrder, Trigger orders.''', default=None, alias='''triggerDirection''')
  pair_id: Optional[str] = Field(description='''Present on a STOP_LOSS/TAKE_PROFIT that was placed together with another order. Stops of one account and market with the same `pairId` are a pair. It is the `orderId` of the order they are attached to, or of the first stop of a pair without one. The stop-loss and the take-profit that protect the whole position (without a `qty`) are a pair too, but have no `pairId`. A resting stop leaves its armed pair in place. Follow each `orderId` to its own end: see POST /v2/createOrder, Paired stops. Omitted on orderHistory.''', default=None, alias='''pairId''')
  active_qty: Optional[str] = Field(default=None, alias='''activeQty''')
  twap: Optional[TwapSchedule] = Field(description='''How a TWAP is worked off: `durationSecs / intervalSecs` slices, the first at once and one every `intervalSecs` after it. Not part of the signed order. See POST /v2/createOrder, TWAP.''', default=None)
  triggered: Optional[bool] = Field(description='''For protective stops, false means armed and true means fired. For a trigger order, false means waiting and true means released; once modified, a released one is an ordinary LIMIT. Always false for any other LIMIT order and for a TWAP, which is never in the book. Fired children are cancel-only; a released trigger order is not. Omitted on orderHistory, where absence means unknown: use openOrders or walletOrderChanges to distinguish phases. On those two surfaces, omission on older deployments can be treated as false. See POST /v2/createOrder for firing and child-order behavior.''', default=None)
  time_in_force: Optional[TimeInForce] = Field(description='''Order time in force (IOC = Immediate or Cancel, GTC = Good Till Cancel, GTT = Good Till Time)''', default=None, alias='''timeInForce''')
  expires_after: Optional[int] = Field(default=None, alias='''expiresAfter''')
  reduce_only: Optional[bool] = Field(description='''Whether this is a reduce-only order, exclusively used for LIMIT IOC and TWAP orders. `STOP_LOSS` / `TAKE_PROFIT` orders and the children they fire into are reduce-only by construction — they close the position and can never open one — yet still report `false` here, because this field mirrors the signed on-chain `OrderDetails.reduceOnly`. Do not read `false` on a stop as permission to open a position.''', default=None, alias='''reduceOnly''')
  post_only: Optional[bool] = Field(description='''Whether this is a post-only (maker-only) order. Mirrors `CreateOrderRequest.postOnly`; updated by `modifyOrder`. See `postOnlyMode` for how a crossing post-only order is handled.''', default=None, alias='''postOnly''')
  post_only_mode: Optional[PostOnlyMode] = Field(description='''How a post-only order that would cross the book is handled. `REJECT` (default) rejects it with `POST_ONLY_WOULD_CROSS_ERROR`. `SLIDE` rests it one tick away from the best opposite price, on its own side, instead, when it can be repriced; otherwise it is rejected the same way. See POST /v2/createOrder, Post-only orders.''', default=None, alias='''postOnlyMode''')
  status: OrderStatus = Field(description='''OPEN includes partially filled resting orders, armed protective stops and their resting children, trigger orders that still wait, and TWAPs that still run. FILLED and CANCELLED are terminal states. Use Order.triggered to tell an order that waits for its trigger from one that is in the book. Requests rejected before order creation return errors, not order-status rows.''')
  created_at: int = Field(alias='''createdAt''')
  last_update_at: int = Field(alias='''lastUpdateAt''')
  cancel_reason: Optional[CancelReason] = Field(description='''Machine-readable cancellation reason. Present only on CANCELLED orders and may be omitted when unavailable. See Cancellation reasons in the REST API Order Entry section for per-code meanings and handling.''', default=None, alias='''cancelReason''')
  cancel_reason_message: Optional[str] = Field(description='''Human-readable explanation of `cancelReason`. Present only when `cancelReason` is present.''', default=None, alias='''cancelReasonMessage''')
  additional_properties: Optional[dict[str, Any]] = Field(default=None, exclude=True)

  @model_serializer(mode='wrap')
  def custom_serializer(self, handler):
    serialized_self = handler(self)
    additional_properties = getattr(self, "additional_properties")
    if additional_properties is not None:
      for key, value in additional_properties.items():
        # Never overwrite existing values, to avoid clashes
        if not key in serialized_self:
          serialized_self[key] = value

    return serialized_self

  @model_validator(mode='before')
  @classmethod
  def unwrap_additional_properties(cls, data):
    if not isinstance(data, dict):
      data = data.model_dump()
    json_properties = list(data.keys())
    known_object_properties = ['exchange_id', 'symbol', 'account_id', 'order_id', 'sequence_number', 'client_order_id', 'qty', 'exec_qty', 'cum_qty', 'avg_fill_px', 'first_fill_id', 'fill_count', 'side', 'limit_px', 'signed_limit_px', 'order_type', 'trigger_px', 'trigger_direction', 'pair_id', 'active_qty', 'twap', 'triggered', 'time_in_force', 'expires_after', 'reduce_only', 'post_only', 'post_only_mode', 'status', 'created_at', 'last_update_at', 'cancel_reason', 'cancel_reason_message', 'additional_properties']
    unknown_object_properties = [element for element in json_properties if element not in known_object_properties]
    # Ignore attempts that validate regular models, only when unknown input is used we add unwrap extensions
    if len(unknown_object_properties) == 0: 
      return data
  
    known_json_properties = ['exchangeId', 'symbol', 'accountId', 'orderId', 'sequenceNumber', 'clientOrderId', 'qty', 'execQty', 'cumQty', 'avgFillPx', 'firstFillId', 'fillCount', 'side', 'limitPx', 'signedLimitPx', 'orderType', 'triggerPx', 'triggerDirection', 'pairId', 'activeQty', 'twap', 'triggered', 'timeInForce', 'expiresAfter', 'reduceOnly', 'postOnly', 'postOnlyMode', 'status', 'createdAt', 'lastUpdateAt', 'cancelReason', 'cancelReasonMessage', 'additionalProperties']
    additional_properties = data.get('additional_properties', {})
    for obj_key in unknown_object_properties:
      if not known_json_properties.__contains__(obj_key):
        additional_properties[obj_key] = data.pop(obj_key, None)
    data['additional_properties'] = additional_properties
    return data

