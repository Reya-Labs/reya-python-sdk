from __future__ import annotations
from typing import Dict, Optional, Any
from pydantic import BaseModel, Field
from sdk.async_api.anonymous_schema97 import AnonymousSchema97
class ExecutionBustReasonAccountNotFound(BaseModel): 
  reason_name: AnonymousSchema97 = Field(alias='''reasonName''')
  account_id: int = Field(description='''Account identifier that does not exist.''', alias='''accountId''')
