from __future__ import annotations
from typing import Dict, Optional, Any
from pydantic import BaseModel, Field
from sdk.async_api.anonymous_schema92 import AnonymousSchema92
class ExecutionBustReasonUnauthorized(BaseModel): 
  reason_name: AnonymousSchema92 = Field(alias='''reasonName''')
  address: str = Field(description='''Address that is not authorized.''')
