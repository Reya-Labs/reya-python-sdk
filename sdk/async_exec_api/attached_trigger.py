from __future__ import annotations
from typing import Any, Dict, Optional
from pydantic import model_serializer, model_validator, BaseModel, Field
from sdk.async_exec_api.trigger_order_type import TriggerOrderType
from sdk.async_exec_api.time_in_force import TimeInForce
class AttachedTrigger(BaseModel): 
  order_type: TriggerOrderType = Field(alias='''orderType''')
  trigger_px: str = Field(alias='''triggerPx''')
  limit_px: str = Field(alias='''limitPx''')
  time_in_force: TimeInForce = Field(description='''Order time in force (IOC = Immediate or Cancel, GTC = Good Till Cancel, GTT = Good Till Time)''', alias='''timeInForce''')
  expires_after: Optional[int] = Field(default=None, alias='''expiresAfter''')
  nonce: str = Field(description='''Must be higher than the nonce of the order it comes with and of the attached stop before it.''')
  signature: str = Field(description='''EIP-712 signature over this stop's own `Order` envelope.''')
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
    known_object_properties = ['order_type', 'trigger_px', 'limit_px', 'time_in_force', 'expires_after', 'nonce', 'signature', 'additional_properties']
    unknown_object_properties = [element for element in json_properties if element not in known_object_properties]
    # Ignore attempts that validate regular models, only when unknown input is used we add unwrap extensions
    if len(unknown_object_properties) == 0: 
      return data
  
    known_json_properties = ['orderType', 'triggerPx', 'limitPx', 'timeInForce', 'expiresAfter', 'nonce', 'signature', 'additionalProperties']
    additional_properties = data.get('additional_properties', {})
    for obj_key in unknown_object_properties:
      if not known_json_properties.__contains__(obj_key):
        additional_properties[obj_key] = data.pop(obj_key, None)
    data['additional_properties'] = additional_properties
    return data

