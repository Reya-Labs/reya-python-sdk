from __future__ import annotations
from typing import Any, Dict, Optional
from pydantic import model_serializer, model_validator, BaseModel, Field

class TwapSchedule(BaseModel): 
  duration_secs: int = Field(description='''Length of the run in seconds. A whole multiple of `intervalSecs`, for at least 2 slices.''', alias='''durationSecs''')
  interval_secs: int = Field(description='''Seconds between two slices.''', alias='''intervalSecs''')
  slippage_bps: Optional[int] = Field(description='''How far from the mark price a slice may trade, in basis points. `limitPx` always applies as well. Always present on an Order.''', default=None, alias='''slippageBps''')
  randomize: Optional[bool] = Field(description='''Make each slice but the last up to 20% smaller or larger. Always present on an Order.''', default=None)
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
    known_object_properties = ['duration_secs', 'interval_secs', 'slippage_bps', 'randomize', 'additional_properties']
    unknown_object_properties = [element for element in json_properties if element not in known_object_properties]
    # Ignore attempts that validate regular models, only when unknown input is used we add unwrap extensions
    if len(unknown_object_properties) == 0: 
      return data
  
    known_json_properties = ['durationSecs', 'intervalSecs', 'slippageBps', 'randomize', 'additionalProperties']
    additional_properties = data.get('additional_properties', {})
    for obj_key in unknown_object_properties:
      if not known_json_properties.__contains__(obj_key):
        additional_properties[obj_key] = data.pop(obj_key, None)
    data['additional_properties'] = additional_properties
    return data

