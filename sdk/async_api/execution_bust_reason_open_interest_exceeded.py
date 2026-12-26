from __future__ import annotations
from typing import Dict, Optional, Any
from pydantic import BaseModel, Field
from sdk.async_api.anonymous_schema157 import AnonymousSchema157
class ExecutionBustReasonOpenInterestExceeded(BaseModel): 
  reason_name: AnonymousSchema157 = Field(alias='''reasonName''')
  market_id: int = Field(description='''Market identifier whose open-interest cap was exceeded.''', alias='''marketId''')
