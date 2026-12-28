from __future__ import annotations
from typing import Dict, Optional, Any
from pydantic import BaseModel, Field
from sdk.async_api.anonymous_schema140 import AnonymousSchema140
from sdk.async_api.anonymous_schema143 import AnonymousSchema143
class ExecutionBustReasonFillExceedsOrderBaseDelta(BaseModel): 
  reason_name: AnonymousSchema140 = Field(alias='''reasonName''')
  fill_amount: str = Field(description='''Fill amount decoded from an 18-decimal fixed-point contract value.''', alias='''fillAmount''')
  order_base_delta: str = Field(description='''Order base delta decoded from an 18-decimal fixed-point contract value.''', alias='''orderBaseDelta''')
  order_role: AnonymousSchema143 = Field(description='''Whether the failed order was the account or counterparty order.''', alias='''orderRole''')
