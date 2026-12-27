#!/usr/bin/env python3
"""
Trade a size in slices over time with a TWAP, and follow it to its end.

A TWAP is one order with one signature. The exchange works it off: here 0.05 ETH in
10 slices, one every 30 seconds, each at most 0.5% from the mark price of its moment
and never above the worst price signed below. This script only watches. Closing it
does not stop the TWAP: Ctrl+C cancels it first.

Requirements:
- CHAIN_ID: The chain ID (1729 for mainnet, 89346162 for testnet)
- PERP_ACCOUNT_ID_1: Your Reya account ID
- PERP_PRIVATE_KEY_1: Your Ethereum private key
- PERP_WALLET_ADDRESS_1: Your wallet address

Usage:
    python -m examples.rest_api.perps.twap
"""
import asyncio
import logging
from decimal import ROUND_DOWN, Decimal

from dotenv import load_dotenv

from sdk.open_api.exceptions import ApiException
from sdk.reya_rest_api import ReyaTradingClient
from sdk.reya_rest_api.models import TwapOrderParameters

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("reya.twap")

SYMBOL = "ETHRUSDPERP"
QTY = "0.05"
DURATION_SECS = 300
INTERVAL_SECS = 30
# The worst price of the whole run: 2% above where the market is now.
WORST_PRICE_FACTOR = Decimal("1.02")
POLL_SECS = 5


async def worst_price(client: ReyaTradingClient) -> str:
    """2% above the mark price, on the market's price grid."""
    mark = Decimal(await client.get_market_mark_price(SYMBOL))
    definitions = await client.reference.get_perp_market_definitions()
    tick = Decimal(next(market.tick_size for market in definitions if market.symbol == SYMBOL))
    return format((mark * WORST_PRICE_FACTOR / tick).to_integral_value(ROUND_DOWN) * tick, "f")


async def follow(client: ReyaTradingClient, order_id: str) -> None:
    """Log the progress of the TWAP until it has ended, then how it ended."""
    traded = None
    while order := next((o for o in await client.get_open_orders() if o.order_id == order_id), None):
        if order.cum_qty != traded:
            traded = order.cum_qty
            logger.info(f"traded {traded} of {order.qty}, average price {order.avg_fill_px or '-'}")
        await asyncio.sleep(POLL_SECS)

    history = await client.get_order_history()
    ended = next((o for o in history.data if o.order_id == order_id and o.status != "OPEN"), None)
    if ended is None:
        logger.info("the TWAP has ended; its last update is not in the order history yet")
        return
    logger.info(f"ended {ended.status.value}: traded {ended.cum_qty} of {ended.qty}")
    if ended.cancel_reason_message:
        logger.info(f"{ended.cancel_reason}: {ended.cancel_reason_message}")


async def main() -> None:
    load_dotenv()
    async with ReyaTradingClient() as client:
        await client.start()
        response = await client.create_twap_order(
            TwapOrderParameters(
                symbol=SYMBOL,
                is_buy=True,
                qty=QTY,
                limit_px=await worst_price(client),
                duration_secs=DURATION_SECS,
                interval_secs=INTERVAL_SECS,
                reduce_only=False,
            )
        )
        logger.info(f"TWAP {response.order_id} is {response.status.value}")
        try:
            await follow(client, response.order_id)
        except asyncio.CancelledError:
            try:
                await client.cancel_order(
                    symbol=SYMBOL, account_id=client.config.account_id, order_id=response.order_id
                )
                logger.info("cancelled; what it has traded stays")
            except ApiException as error:
                logger.error(f"the cancel failed, the TWAP may still run: {error}")
            raise


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
