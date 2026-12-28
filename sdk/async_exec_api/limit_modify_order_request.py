from __future__ import annotations
from typing import Any, Dict, Optional
from pydantic import field_validator, model_serializer, model_validator, BaseModel, Field
from sdk.async_exec_api.time_in_force import TimeInForce
from sdk.async_exec_api.limit_order_type import LimitOrderType
from sdk.async_exec_api.post_only_mode import PostOnlyMode
class LimitModifyOrderRequest(BaseModel): 
  order_id: Optional[str] = Field(description='''Reya-assigned order ID of the order to modify. If present, this is the canonical lookup key; `clientOrderId`, when also present, restates the resting order's immutable client id.''', default=None, alias='''orderId''')
  client_order_id: Optional[str] = Field(description='''Restated client-provided order ID, as a decimal string (`uint64`). Used as the lookup key only when `orderId` is absent, and then it must be non-zero. If `orderId` is present, this field restates the resting order's immutable client id for signing; omit it when the resting order has no client id. Do not send a placeholder value. The modification cannot assign a new `clientOrderId`.''', default=None, alias='''clientOrderId''')
  symbol: str = Field(description='''Trading symbol (e.g., BTCRUSDPERP, WETHRUSD)''')
  account_id: int = Field(alias='''accountId''')
  exchange_id: int = Field(alias='''exchangeId''')
  is_buy: bool = Field(description='''Order side. Immutable — restate the resting order's value. Combined with `qty`, sets the signed `OrderDetails.quantity` (int256). A mismatch is rejected with `INPUT_VALIDATION_ERROR`.''', alias='''isBuy''')
  time_in_force: TimeInForce = Field(description='''Order time in force (IOC = Immediate or Cancel, GTC = Good Till Cancel, GTT = Good Till Time)''', alias='''timeInForce''')
  trigger_px: Optional[str] = Field(default=None, alias='''triggerPx''')
  limit_px: str = Field(alias='''limitPx''')
  qty: Optional[str] = Field(default=None)
  expires_after: Optional[int] = Field(default=None, alias='''expiresAfter''')
  signature: str = Field(description='''Fresh EIP-712 signature over the full post-modify order state — the same `Order` envelope as `createOrder`, with the modified values substituted into `OrderDetails`. See the EIP-712 signing reference in the Reya docs (https://docs.reya.xyz/developers/readme/signatures-and-nonces) for the exact typehash string and signing algorithm.''')
  nonce: str = Field(description='''Monotonically increasing per-signer nonce. A fresh nonce is required for every modification; a reused nonce is rejected with `INVALID_NONCE_ERROR`.''')
  signer_wallet: str = Field(alias='''signerWallet''')
  deadline: int = Field()
  order_type: LimitOrderType = Field(alias='''orderType''')
  reduce_only: bool = Field(description='''Signed OrderDetails.reduceOnly. Required and immutable on LIMIT modifications. Omit for STOP_LOSS/TAKE_PROFIT, including false: the SDK and server reconstruct the fixed signed value false; omission never inherits stored state.''', alias='''reduceOnly''')
  post_only: bool = Field(description='''Post-modify maker-only flag, required for LIMIT. Omit for STOP_LOSS/TAKE_PROFIT, including false: the SDK and server reconstruct the fixed signed value false. A post-only LIMIT modification that would cross is rejected with POST_ONLY_WOULD_CROSS_ERROR and leaves the order unchanged unless `postOnlyMode` is `SLIDE`.''', alias='''postOnly''')
  twap: Optional[Any] = Field(description='''A TWAP cannot be modified. Cancel it and place a new one.''', default=None)
  post_only_mode: Optional[PostOnlyMode] = Field(description='''How a post-only order that would cross the book is handled. `REJECT` (default) rejects it with `POST_ONLY_WOULD_CROSS_ERROR`. `SLIDE` rests it one tick away from the best opposite price, on its own side, instead, when it can be repriced; otherwise it is rejected the same way. See POST /v2/createOrder, Post-only orders.''', default=None, alias='''postOnlyMode''')
  trigger_direction: Optional[Any] = Field(description='''Must be omitted: set only when the order is created.''', default=None, alias='''triggerDirection''')
  attached_triggers: Optional[Any] = Field(description='''Must be omitted: stops are attached only when an order is created.''', default=None, alias='''attachedTriggers''')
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
    known_object_properties = ['order_id', 'client_order_id', 'symbol', 'account_id', 'exchange_id', 'is_buy', 'time_in_force', 'trigger_px', 'limit_px', 'qty', 'expires_after', 'signature', 'nonce', 'signer_wallet', 'deadline', 'order_type', 'reduce_only', 'post_only', 'twap', 'post_only_mode', 'trigger_direction', 'attached_triggers', 'additional_properties']
    unknown_object_properties = [element for element in json_properties if element not in known_object_properties]
    # Ignore attempts that validate regular models, only when unknown input is used we add unwrap extensions
    if len(unknown_object_properties) == 0: 
      return data
  
    known_json_properties = ['orderId', 'clientOrderId', 'symbol', 'accountId', 'exchangeId', 'isBuy', 'timeInForce', 'triggerPx', 'limitPx', 'qty', 'expiresAfter', 'signature', 'nonce', 'signerWallet', 'deadline', 'orderType', 'reduceOnly', 'postOnly', 'twap', 'postOnlyMode', 'triggerDirection', 'attachedTriggers', 'additionalProperties']
    additional_properties = data.get('additional_properties', {})
    for obj_key in unknown_object_properties:
      if not known_json_properties.__contains__(obj_key):
        additional_properties[obj_key] = data.pop(obj_key, None)
    data['additional_properties'] = additional_properties
    return data


  @field_validator('twap', 'trigger_direction', 'attached_triggers', mode='before')
  @classmethod
  def reject_forbidden_fields(cls, value):
    raise ValueError('These fields must be omitted: twap, triggerDirection, attachedTriggers')
