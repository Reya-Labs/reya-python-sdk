from __future__ import annotations
from typing import Dict, Optional, Any
from pydantic import BaseModel, Field
from sdk.async_api.anonymous_schema82 import AnonymousSchema82
class ExecutionBustReasonAccountNotFound(BaseModel): 
  reason_name: AnonymousSchema82 = Field(alias='''reasonName''')
  account_id: int = Field(description='''Account identifier that does not exist.''', alias='''accountId''')
