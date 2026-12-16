from __future__ import annotations
from typing import Any, List, Dict, Optional
from pydantic import BaseModel, Field
from sdk.async_api.channel_data_message_type import ChannelDataMessageType
from sdk.async_api.depth_rpi_update import DepthRpiUpdate
class MarketDepthRpiUpdatePayload(BaseModel): 
  type: ChannelDataMessageType = Field(description='''Message type for channel data updates''')
  timestamp: float = Field(description='''Update timestamp (milliseconds)''')
  channel: str = Field(description='''Channel pattern for RPI market depth snapshots''')
  data: DepthRpiUpdate = Field(description='''An exact diff from the previous bounded RPI depth view to the next, with the same rules as DepthUpdate. A level's `qty` and `rpiQty` are both absolute values. Either side may be empty, but at least one side contains a changed level.''')
