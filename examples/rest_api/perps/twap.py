#!/usr/bin/env python3
"""
Trade a size in slices over time with a TWAP, and follow it to its end.

A TWAP is one order with one signature. The exchange works it off: here 0.05 ETH in
10 slices, one every 30 seconds, each at most 0.5% from the mark price of its moment
and never above the worst price signed below. This script only watches. Killing it
does not stop the TWAP; Ctrl+C cancels the TWAP first.

Requirements:
- CHAIN_ID: The chain ID (1729 for mainnet, 89346162 for testnet)
- PERP_ACCOUNT_ID_1: Your Reya account ID
- PERP_PRIVATE_KEY_1: Your Ethereum private key
- PERP_WALLET_ADDRESS_1: Your wallet address

Usage:
    python -m examples.rest_api.perps.twap
"""
from typing import Optional

import asyncio
import logging
import time
from decimal import ROUND_DOWN, Decimal

from dotenv import load_dotenv

from sdk.open_api.exceptions import ApiException
from sdk.open_api.models.order import Order
from sdk.open_api.models.order_status import OrderStatus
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
# How long the TWAP may be neither open nor ended before this script stops asking.
GIVE_UP_SECS = 60


async def worst_price(client: ReyaTradingClient) -> str:
    """2% above the mark price, on the market's price grid."""
    mark = Decimal(await client.get_market_mark_price(SYMBOL))
    definitions = await client.reference.get_perp_market_definitions()
    tick = Decimal(next(market.tick_size for market in definitions if market.symbol == SYMBOL))
    return format((mark * WORST_PRICE_FACTOR / tick).to_integral_value(ROUND_DOWN) * tick, "f")


async def last_update(client: ReyaTradingClient, order_id: str) -> Optional[Order]:
    """How the TWAP ended, or None if the order history does not say yet."""
    history = await client.get_order_history()
    return next((o for o in history.data if is_ours(client, o, order_id) and o.status != OrderStatus.OPEN), None)


def is_ours(client: ReyaTradingClient, order: Order, order_id: str) -> bool:
    """Order ids repeat across markets, so the id alone is not enough."""
    return (order.account_id, order.symbol, order.order_id) == (client.config.account_id, SYMBOL, order_id)


async def follow(client: ReyaTradingClient, order_id: str) -> None:
    """Log the progress of the TWAP until it has ended, then how it ended.

    Only its last update says that it has ended. It can be missing from the open
    orders for other reasons, for example in the first moments after its creation.
    """
    traded = None
    missing_since: Optional[float] = None
    while True:
        order = next((o for o in await client.get_open_orders() if is_ours(client, o, order_id)), None)
        if order is not None:
            missing_since = None
            if order.cum_qty != traded:
                traded = order.cum_qty
                logger.info(f"traded {traded} of {order.qty}, average price {order.avg_fill_px or '-'}")
        elif (ended := await last_update(client, order_id)) is not None:
            logger.info(f"ended {ended.status.value}: traded {ended.cum_qty} of {ended.qty}")
            if ended.cancel_reason_message:
                logger.info(f"{ended.cancel_reason}: {ended.cancel_reason_message}")
            return
        elif missing_since is None:
            missing_since = time.monotonic()
        elif time.monotonic() - missing_since > GIVE_UP_SECS:
            logger.warning(f"unknown: TWAP {order_id} is not open and has no last update. It may still be running.")
            return
        await asyncio.sleep(POLL_SECS)


async def run(client: ReyaTradingClient, params: TwapOrderParameters) -> None:
    """Place the TWAP and follow it. If this is interrupted, cancel it."""
    # A task of its own: an interrupt while the request is on its way must not lose
    # the id of an order that was placed.
    creating = asyncio.create_task(client.create_twap_order(params))
    try:
        response = await asyncio.shield(creating)
        logger.info(f"TWAP {response.order_id} is {response.status.value}")
        await follow(client, response.order_id)
    except asyncio.CancelledError:
        response = await creating
        try:
            await client.cancel_order(symbol=SYMBOL, account_id=client.config.account_id, order_id=response.order_id)
            logger.info("cancelled; what it has traded stays")
        except ApiException as error:
            logger.error(f"the cancel of TWAP {response.order_id} failed, it may still be running: {error}")
        raise


async def main() -> None:
    load_dotenv()
    async with ReyaTradingClient() as client:
        await client.start()
        await run(
            client,
            TwapOrderParameters(
                symbol=SYMBOL,
                is_buy=True,
                qty=QTY,
                limit_px=await worst_price(client),
                duration_secs=DURATION_SECS,
                interval_secs=INTERVAL_SECS,
                reduce_only=False,
            ),
        )


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
