from __future__ import annotations
from typing import Dict, Optional, Any
from pydantic import BaseModel, Field
from sdk.async_api.anonymous_schema86 import AnonymousSchema86
class ExecutionBustReasonAccountNotFound(BaseModel): 
  reason_name: AnonymousSchema86 = Field(alias='''reasonName''')
  account_id: int = Field(description='''Account identifier that does not exist.''', alias='''accountId''')
