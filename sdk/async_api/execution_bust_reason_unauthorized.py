from __future__ import annotations
from typing import Dict, Optional, Any
from pydantic import BaseModel, Field
from sdk.async_api.anonymous_schema103 import AnonymousSchema103
class ExecutionBustReasonUnauthorized(BaseModel): 
  reason_name: AnonymousSchema103 = Field(alias='''reasonName''')
  address: str = Field(description='''Address that is not authorized.''')
