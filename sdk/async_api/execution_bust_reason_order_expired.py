from __future__ import annotations
from typing import Dict, Optional, Any
from pydantic import BaseModel, Field
from sdk.async_api.anonymous_schema124 import AnonymousSchema124
class ExecutionBustReasonOrderExpired(BaseModel): 
  reason_name: AnonymousSchema124 = Field(alias='''reasonName''')
  expired_at: int = Field(description='''Order expiration timestamp.''', alias='''expiredAt''')
