from __future__ import annotations
from typing import Dict, Optional, Any
from pydantic import BaseModel, Field
from sdk.async_api.anonymous_schema159 import AnonymousSchema159
class ExecutionBustReasonAccountType(BaseModel): 
  reason_name: AnonymousSchema159 = Field(alias='''reasonName''')
  account_id: int = Field(description='''Account identifier whose account type failed the check.''', alias='''accountId''')
