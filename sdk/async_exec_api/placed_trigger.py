from __future__ import annotations
from typing import Any, Dict, Optional
from pydantic import model_serializer, model_validator, BaseModel, Field
from sdk.async_exec_api.trigger_order_type import TriggerOrderType
from sdk.async_exec_api.order_status import OrderStatus
from sdk.async_exec_api.cancel_reason import CancelReason
class PlacedTrigger(BaseModel): 
  order_id: str = Field(alias='''orderId''')
  order_type: TriggerOrderType = Field(alias='''orderType''')
  status: OrderStatus = Field(description='''OPEN includes partially filled resting orders, armed protective stops and their resting children, trigger orders that still wait, and TWAPs that still run. FILLED and CANCELLED are terminal states. Use Order.triggered to tell an order that waits for its trigger from one that is in the book. Requests rejected before order creation return errors, not order-status rows.''')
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
    known_object_properties = ['order_id', 'order_type', 'status', 'cancel_reason', 'cancel_reason_message', 'additional_properties']
    unknown_object_properties = [element for element in json_properties if element not in known_object_properties]
    # Ignore attempts that validate regular models, only when unknown input is used we add unwrap extensions
    if len(unknown_object_properties) == 0: 
      return data
  
    known_json_properties = ['orderId', 'orderType', 'status', 'cancelReason', 'cancelReasonMessage', 'additionalProperties']
    additional_properties = data.get('additional_properties', {})
    for obj_key in unknown_object_properties:
      if not known_json_properties.__contains__(obj_key):
        additional_properties[obj_key] = data.pop(obj_key, None)
    data['additional_properties'] = additional_properties
    return data

