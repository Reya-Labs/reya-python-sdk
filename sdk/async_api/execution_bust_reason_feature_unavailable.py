from __future__ import annotations
from typing import Dict, Optional, Any
from pydantic import BaseModel, Field
from sdk.async_api.anonymous_schema159 import AnonymousSchema159
class ExecutionBustReasonFeatureUnavailable(BaseModel): 
  reason_name: AnonymousSchema159 = Field(alias='''reasonName''')
  feature: str = Field(description='''Feature identifier that is disabled.''')
