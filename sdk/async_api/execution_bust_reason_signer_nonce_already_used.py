from __future__ import annotations
from typing import Dict, Optional, Any
from pydantic import BaseModel, Field
from sdk.async_api.anonymous_schema98 import AnonymousSchema98
class ExecutionBustReasonSignerNonceAlreadyUsed(BaseModel): 
  reason_name: AnonymousSchema98 = Field(alias='''reasonName''')
  signer: str = Field(description='''Signer address that already used the nonce.''')
  nonce: str = Field(description='''Signer nonce that was already consumed. Kept as a string because contract nonces are uint256.''')
