from __future__ import annotations
from typing import Dict, Optional, Any
from pydantic import BaseModel, Field
from sdk.async_api.anonymous_schema96 import AnonymousSchema96
class ExecutionBustReasonNameOnly(BaseModel): 
  reason_name: AnonymousSchema96 = Field(alias='''reasonName''')
