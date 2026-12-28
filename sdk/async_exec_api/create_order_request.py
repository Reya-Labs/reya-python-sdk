from __future__ import annotations
from typing import Any, List, Dict, Optional
from pydantic import model_serializer, model_validator, BaseModel, Field
from sdk.async_exec_api.order_type import OrderType
from sdk.async_exec_api.time_in_force import TimeInForce
from sdk.async_exec_api.trigger_direction import TriggerDirection
from sdk.async_exec_api.attached_trigger import AttachedTrigger
from sdk.async_exec_api.twap_schedule import TwapSchedule
from sdk.async_exec_api.post_only_mode import PostOnlyMode
class CreateOrderRequest(BaseModel): 
  exchange_id: int = Field(alias='''exchangeId''')
  symbol: str = Field(description='''Trading symbol (e.g., BTCRUSDPERP, WETHRUSD)''')
  account_id: int = Field(alias='''accountId''')
  is_buy: bool = Field(description='''Whether this is a buy order. Combined with `qty`, determines the signed `OrderDetails.quantity` (int256): positive for buy/long, negative for sell/short.''', alias='''isBuy''')
  limit_px: str = Field(alias='''limitPx''')
  qty: Optional[str] = Field(default=None)
  order_type: OrderType = Field(description='''Order type aligned with the on-chain `OrderDetails.orderType` enum: LIMIT (0) = limit order, STOP_LOSS (1) = stop-loss trigger order, TAKE_PROFIT (2) = take-profit trigger order, TWAP (3) = order worked off in slices over time.''', alias='''orderType''')
  time_in_force: TimeInForce = Field(description='''Order time in force (IOC = Immediate or Cancel, GTC = Good Till Cancel, GTT = Good Till Time)''', alias='''timeInForce''')
  trigger_px: Optional[str] = Field(default=None, alias='''triggerPx''')
  trigger_direction: Optional[TriggerDirection] = Field(description='''Which way the mark price must move to release a trigger order: `ABOVE` when it rises to `triggerPx`, `BELOW` when it falls to it. See POST /v2/createOrder, Trigger orders.''', default=None, alias='''triggerDirection''')
  attached_triggers: Optional[List[AttachedTrigger]] = Field(description='''Stops placed together with this order; all of them are accepted or none. On a LIMIT: at most one STOP_LOSS and one TAKE_PROFIT that protect what it fills. On a STOP_LOSS or TAKE_PROFIT: the one stop of the other type it is paired with. See POST /v2/createOrder, Attached stops and pairs. An answer without these stops in its `attachedTriggers` does not confirm them: the order itself was accepted, so look at your open orders, your positions and your executions before you send anything again.''', default=None, alias='''attachedTriggers''')
  twap: Optional[TwapSchedule] = Field(description='''How a TWAP is worked off: `durationSecs / intervalSecs` slices, the first at once and one every `intervalSecs` after it. Not part of the signed order. See POST /v2/createOrder, TWAP.''', default=None)
  reduce_only: Optional[bool] = Field(description='''Reduce-only intent. Required only for perp IOC and TWAP orders. Omit this field for every other order class: perp GTC/GTT, STOP_LOSS/TAKE_PROFIT, and all spot orders. Sending the field, including `false`, for those order classes is rejected with `INPUT_VALIDATION_ERROR`. Omitted values map to `false` in the signed on-chain `OrderDetails.reduceOnly` field.''', default=None, alias='''reduceOnly''')
  post_only: Optional[bool] = Field(description='''Post-only (maker-only) intent for LIMIT GTC/GTT orders; rejected on IOC and TWAP. Omit for STOP_LOSS/TAKE_PROFIT, including false: triggers sign OrderDetails.postOnly=false. A post-only LIMIT that would cross is rejected with POST_ONLY_WOULD_CROSS_ERROR unless `postOnlyMode` is `SLIDE`.''', default=None, alias='''postOnly''')
  post_only_mode: Optional[PostOnlyMode] = Field(description='''How a post-only order that would cross the book is handled. `REJECT` (default) rejects it with `POST_ONLY_WOULD_CROSS_ERROR`. `SLIDE` rests it one tick away from the best opposite price, on its own side, instead, when it can be repriced; otherwise it is rejected the same way. See POST /v2/createOrder, Post-only orders.''', default=None, alias='''postOnlyMode''')
  signature: str = Field(description='''EIP-712 signature over the `Order(uint256 verifyingChainId, uint256 deadline, OrderDetails order)` envelope. See the EIP-712 signing reference in the Reya docs (https://docs.reya.xyz/developers/readme/signatures-and-nonces) for the exact typehash string and signing algorithm.''')
  nonce: str = Field(description='''Monotonically increasing per-signer nonce. Maps to on-chain `OrderDetails.nonce`.''')
  signer_wallet: str = Field(alias='''signerWallet''')
  deadline: int = Field()
  expires_after: Optional[int] = Field(default=None, alias='''expiresAfter''')
  client_order_id: Optional[str] = Field(description='''Client-provided correlation ID, signed as OrderDetails.clientOrderId (uint64). Omit when unused; otherwise send a non-zero decimal string to preserve precision.''', default=None, alias='''clientOrderId''')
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
    known_object_properties = ['exchange_id', 'symbol', 'account_id', 'is_buy', 'limit_px', 'qty', 'order_type', 'time_in_force', 'trigger_px', 'trigger_direction', 'attached_triggers', 'twap', 'reduce_only', 'post_only', 'post_only_mode', 'signature', 'nonce', 'signer_wallet', 'deadline', 'expires_after', 'client_order_id', 'additional_properties']
    unknown_object_properties = [element for element in json_properties if element not in known_object_properties]
    # Ignore attempts that validate regular models, only when unknown input is used we add unwrap extensions
    if len(unknown_object_properties) == 0: 
      return data
  
    known_json_properties = ['exchangeId', 'symbol', 'accountId', 'isBuy', 'limitPx', 'qty', 'orderType', 'timeInForce', 'triggerPx', 'triggerDirection', 'attachedTriggers', 'twap', 'reduceOnly', 'postOnly', 'postOnlyMode', 'signature', 'nonce', 'signerWallet', 'deadline', 'expiresAfter', 'clientOrderId', 'additionalProperties']
    additional_properties = data.get('additional_properties', {})
    for obj_key in unknown_object_properties:
      if not known_json_properties.__contains__(obj_key):
        additional_properties[obj_key] = data.pop(obj_key, None)
    data['additional_properties'] = additional_properties
    return data

