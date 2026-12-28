from __future__ import annotations
from typing import Dict, Optional, Any
from pydantic import BaseModel, Field
from sdk.async_api.anonymous_schema148 import AnonymousSchema148
class ExecutionBustReasonFeatureUnavailable(BaseModel): 
  reason_name: AnonymousSchema148 = Field(alias='''reasonName''')
  feature: str = Field(description='''Feature identifier that is disabled.''')
