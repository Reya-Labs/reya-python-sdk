from __future__ import annotations
from typing import Dict, Optional, Any
from pydantic import BaseModel, Field
from sdk.async_api.anonymous_schema155 import AnonymousSchema155
from sdk.async_api.anonymous_schema158 import AnonymousSchema158
class ExecutionBustReasonFillExceedsOrderBaseDelta(BaseModel): 
  reason_name: AnonymousSchema155 = Field(alias='''reasonName''')
  fill_amount: str = Field(description='''Fill amount decoded from an 18-decimal fixed-point contract value.''', alias='''fillAmount''')
  order_base_delta: str = Field(description='''Order base delta decoded from an 18-decimal fixed-point contract value.''', alias='''orderBaseDelta''')
  order_role: AnonymousSchema158 = Field(description='''Whether the failed order was the account or counterparty order.''', alias='''orderRole''')
