from __future__ import annotations
from typing import Any, Dict, Optional
from pydantic import model_serializer, model_validator, BaseModel, Field
from sdk.async_api.side import Side
from sdk.async_api.execution_type import ExecutionType
class PerpExecution(BaseModel): 
  exchange_id: int = Field(alias='''exchangeId''')
  symbol: str = Field(description='''Trading symbol (e.g., BTCRUSDPERP, WETHRUSD)''')
  taker_account_id: int = Field(alias='''takerAccountId''')
  maker_account_id: Optional[int] = Field(default=None, alias='''makerAccountId''')
  taker_order_id: Optional[str] = Field(description='''Order ID for the taker. Absent for legacy V2 executions and omitted when not meaningful.''', default=None, alias='''takerOrderId''')
  maker_order_id: Optional[str] = Field(description='''Order ID for the maker. Absent for legacy V2, ADL, and MARKET_CLOSE executions and omitted when not meaningful.''', default=None, alias='''makerOrderId''')
  qty: str = Field()
  side: Side = Field(description='''Order side (B = Buy/Bid, A = Ask/Sell)''')
  price: str = Field()
  mark_price: Optional[str] = Field(default=None, alias='''markPrice''')
  taker_fee: str = Field(alias='''takerFee''')
  protocol_fee_credit: Optional[str] = Field(default=None, alias='''protocolFeeCredit''')
  referrer_fee_credit: Optional[str] = Field(default=None, alias='''referrerFeeCredit''')
  taker_rebate_credit: Optional[str] = Field(default=None, alias='''takerRebateCredit''')
  pool_fee_credit: Optional[str] = Field(default=None, alias='''poolFeeCredit''')
  maker_fee: Optional[str] = Field(default=None, alias='''makerFee''')
  taker_opening_fee: Optional[str] = Field(description='''Deprecated: an estimate, takerFee scaled by the position's entry price over the execution price, not a fee that was charged. Absent for position-extending executions.''', default=None, alias='''takerOpeningFee''')
  maker_opening_fee: Optional[str] = Field(description='''Deprecated: an estimate, `makerFee` scaled by the position's entry price over the execution price, not a fee that was charged. Omitted when `makerFee` is absent and on position-extending executions.''', default=None, alias='''makerOpeningFee''')
  type: ExecutionType = Field(description='''Type of execution. MARKET_CLOSE is the terminal execution used to close residual positions when a market is force-closed.''')
  timestamp: int = Field()
  sequence_number: int = Field(alias='''sequenceNumber''')
  fill_id: Optional[str] = Field(description='''Stable fill identifier. Use it to correlate the execution with the fill range reported by order responses and order updates.''', default=None, alias='''fillId''')
  taker_realized_pnl: Optional[str] = Field(description='''Deprecated: use takerPriceVariationPnl, and GET /wallet/{address}/fundingPayments for funding. takerPriceVariationPnl + takerFundingPnl, in rUSD. Absent for position-extending executions.''', default=None, alias='''takerRealizedPnl''')
  maker_realized_pnl: Optional[str] = Field(description='''Deprecated: use makerPriceVariationPnl, and GET /wallet/{address}/fundingPayments for funding. makerPriceVariationPnl + makerFundingPnl, in rUSD. Absent when counterparty state is unavailable, the execution is position-extending, or the execution is ADL or MARKET_CLOSE.''', default=None, alias='''makerRealizedPnl''')
  taker_price_variation_pnl: Optional[str] = Field(default=None, alias='''takerPriceVariationPnl''')
  maker_price_variation_pnl: Optional[str] = Field(default=None, alias='''makerPriceVariationPnl''')
  taker_funding_pnl: Optional[str] = Field(description='''Deprecated: funding is reported per hour by GET /wallet/{address}/fundingPayments. This figure is the closed size's funding since the position's average entry funding value, not funding that was paid at this execution. In rUSD. Absent for position-extending executions.''', default=None, alias='''takerFundingPnl''')
  maker_funding_pnl: Optional[str] = Field(description='''Deprecated: funding is reported per hour by GET /wallet/{address}/fundingPayments. This figure is the closed size's funding since the position's average entry funding value, not funding that was paid at this execution. In rUSD. Absent when counterparty state is unavailable, the execution is position-extending, or the execution is ADL or MARKET_CLOSE.''', default=None, alias='''makerFundingPnl''')
  is_rpi: Optional[bool] = Field(description='''`true` when the maker order was an RPI order, so the taker traded against RPI liquidity (see POST /v2/createOrder, RPI orders). Best effort: absent when not known, including executions settled before RPI orders existed and ADL and MARKET_CLOSE executions. Absence does not prove that the maker order was not an RPI order.''', default=None, alias='''isRpi''')
  additional_properties: Optional[dict[str, Any]] = Field(default=None, exclude=True)

  @model_serializer(mode='wrap')
  def custom_serializer(self, handler):
    serialized_self = handler(self)
    additional_properties = getattr(self, "additional_properties")
    if additional_properties is not None:
      for key, value in additional_properties.items():
        # Never overwrite existing values, to avoid clashes
        if not key in serialized_self:
          serialized_self[key] = value

    return serialized_self

  @model_validator(mode='before')
  @classmethod
  def unwrap_additional_properties(cls, data):
    if not isinstance(data, dict):
      data = data.model_dump()
    json_properties = list(data.keys())
    known_object_properties = ['exchange_id', 'symbol', 'taker_account_id', 'maker_account_id', 'taker_order_id', 'maker_order_id', 'qty', 'side', 'price', 'mark_price', 'taker_fee', 'protocol_fee_credit', 'referrer_fee_credit', 'taker_rebate_credit', 'pool_fee_credit', 'maker_fee', 'taker_opening_fee', 'maker_opening_fee', 'type', 'timestamp', 'sequence_number', 'fill_id', 'taker_realized_pnl', 'maker_realized_pnl', 'taker_price_variation_pnl', 'maker_price_variation_pnl', 'taker_funding_pnl', 'maker_funding_pnl', 'is_rpi', 'additional_properties']
    unknown_object_properties = [element for element in json_properties if element not in known_object_properties]
    # Ignore attempts that validate regular models, only when unknown input is used we add unwrap extensions
    if len(unknown_object_properties) == 0: 
      return data
  
    known_json_properties = ['exchangeId', 'symbol', 'takerAccountId', 'makerAccountId', 'takerOrderId', 'makerOrderId', 'qty', 'side', 'price', 'markPrice', 'takerFee', 'protocolFeeCredit', 'referrerFeeCredit', 'takerRebateCredit', 'poolFeeCredit', 'makerFee', 'takerOpeningFee', 'makerOpeningFee', 'type', 'timestamp', 'sequenceNumber', 'fillId', 'takerRealizedPnl', 'makerRealizedPnl', 'takerPriceVariationPnl', 'makerPriceVariationPnl', 'takerFundingPnl', 'makerFundingPnl', 'isRpi', 'additionalProperties']
    additional_properties = data.get('additional_properties', {})
    for obj_key in unknown_object_properties:
      if not known_json_properties.__contains__(obj_key):
        additional_properties[obj_key] = data.pop(obj_key, None)
    data['additional_properties'] = additional_properties
    return data

