from __future__ import annotations
from typing import Dict, Optional, Any
from pydantic import BaseModel, Field
from sdk.async_api.anonymous_schema163 import AnonymousSchema163
class ExecutionBustReasonAccountType(BaseModel): 
  reason_name: AnonymousSchema163 = Field(alias='''reasonName''')
  account_id: int = Field(description='''Account identifier whose account type failed the check.''', alias='''accountId''')
