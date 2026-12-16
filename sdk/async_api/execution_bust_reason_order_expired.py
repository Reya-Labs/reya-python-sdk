from __future__ import annotations
from typing import Dict, Optional, Any
from pydantic import BaseModel, Field
from sdk.async_api.anonymous_schema135 import AnonymousSchema135
class ExecutionBustReasonOrderExpired(BaseModel): 
  reason_name: AnonymousSchema135 = Field(alias='''reasonName''')
  expired_at: int = Field(description='''Order expiration timestamp.''', alias='''expiredAt''')
