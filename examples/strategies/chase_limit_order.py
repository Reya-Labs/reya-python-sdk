"""Rest at the best price on your own side of the book, and follow it until the order fills.

A "chase" order, run by the client. The venue sees an ordinary post-only limit order that is
modified now and then. Every five seconds it:

1. reads the book and leaves out your own orders, so it follows other people's best price;
2. joins that price with ``modify_order`` when it moved, and never steps ahead of it. A price
   counts only if it was already there at the check before, so an order shown for a moment
   doesn't pull yours along;
3. stays within ``--max-distance-pct`` of the price it started at. There it rests, and follows
   again when the best price comes back;
4. sets the order's expiry an hour ahead with every modify, and renews it when ten minutes are
   left. Stop the program and the order stops moving, and expires within the hour.

It ends when the order fills, is cancelled, or was changed by somebody else.

A modify keeps the order's ID and restates its total size, so a fill at the same moment can't
make it bigger. A post-only modify that would cross is refused and leaves the order where it was.
Any modify but a smaller size costs the order its place in the queue.

Dry run by default: it prints the order it would place and stops. Add ``--live`` to send.
Rate limits: at most 12 modifies a minute, of the Standard tier's 60 creates and modifies.

Configured from the SDK's ``.env``, like the other examples. Try it on devnet1 first.

Usage:
    python -m examples.strategies.chase_limit_order --symbol ETHRUSDPERP --side buy --qty 0.01 \
        [--max-distance-pct 1] [--live]
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import time
from dataclasses import dataclass
from decimal import Decimal

from sdk.open_api.exceptions import ApiException
from sdk.open_api.models.depth_snapshot import DepthSnapshot
from sdk.open_api.models.order import Order
from sdk.open_api.models.order_type import OrderType
from sdk.open_api.models.time_in_force import TimeInForce
from sdk.reya_rest_api import ReyaTradingClient
from sdk.reya_rest_api.models.orders import LimitOrderParameters, ModifyOrderParameters

from .price_cross_entry import error_code, new_client_order_id, round_down, round_up, send_entry, wire

logger = logging.getLogger("chase_limit_order")

CHECK_EVERY_S = 5
LIFETIME_S = 3600
RENEW_WHEN_LEFT_S = 660  # the engine takes an order off 60 s before its expiry
RATE_LIMIT_PAUSE_S = 15

# Refusals that leave the order where it was and may not come again.
TRY_AGAIN = {
    "CAPACITY_LIMITED_ERROR",
    "INVALID_NONCE_ERROR",
    "MODIFY_ALREADY_HELD_ERROR",
    "POST_ONLY_WOULD_CROSS_ERROR",
    "RATE_LIMITED_ERROR",
}
# The order filled, or is off the book: the next check says so.
ORDER_IS_GONE = {"MODIFY_QTY_BELOW_FILLED_ERROR", "ORDER_NOT_FOUND_ERROR"}


@dataclass(frozen=True)
class Resting:
    """What the chase last asked its order to be."""

    price: Decimal
    expires_after: int


def furthest_price(start: Decimal, is_buy: bool, max_distance: Decimal, tick: Decimal) -> Decimal:
    """The last price allowed, on the tick and never past the distance."""
    if is_buy:
        return round_down(start * (1 + max_distance), tick)
    return round_up(start * (1 - max_distance), tick)


def is_in_the_book(order: Order) -> bool:
    """Not while it waits for its trigger price, and never as a TWAP. A stop that fired and rests is."""
    if order.order_type == OrderType.TWAP:
        return False
    return order.trigger_px is None or bool(order.triggered)


def others_prices(depth: DepthSnapshot, is_buy: bool, own: list[Order]) -> set[Decimal]:
    """The prices on one side of the book where somebody else rests."""
    left = {Decimal(level.px): Decimal(level.qty) for level in (depth.bids if is_buy else depth.asks)}
    for order in filter(is_in_the_book, own):
        price = Decimal(order.limit_px)
        if order.symbol == depth.symbol and (order.side.value == "B") == is_buy and price in left:
            left[price] -= Decimal(order.qty or "0") - Decimal(order.cum_qty or "0")
    return {price for price, qty in left.items() if qty > 0}


def next_price(now: set[Decimal], before: set[Decimal], is_buy: bool, limit: Decimal, current: Decimal) -> Decimal:
    """Where the order should rest: the best price there at both checks, or the furthest allowed."""
    settled = now & before
    if not settled:
        return current
    return min(max(settled), limit) if is_buy else max(min(settled), limit)


async def find_order(client: ReyaTradingClient, symbol: str, order_id: str) -> tuple[Order | None, list[Order]]:
    """The order and all open ones. Order IDs are unique per market only."""
    orders = await client.get_open_orders()
    return next((order for order in orders if (order.symbol, order.order_id) == (symbol, order_id)), None), orders


async def why_it_ended(client: ReyaTradingClient, symbol: str, order_id: str) -> str:
    for order in (await client.get_order_history()).data:
        if (order.symbol, order.order_id) == (symbol, order_id) and order.status.value != "OPEN":
            reason = f" ({order.cancel_reason.value})" if order.cancel_reason else ""
            return f"{order.status.value}{reason}, filled {order.cum_qty or '0'} of {order.qty}"
    return "no longer open"


async def chase(client: ReyaTradingClient, order: LimitOrderParameters, order_id: str, limit: Decimal) -> int:
    asked = [Resting(Decimal(order.limit_px), order.expires_after or 0)]
    before: set[Decimal] = set()
    while True:
        await asyncio.sleep(CHECK_EVERY_S)
        try:
            resting, own = await find_order(client, order.symbol, order_id)
            depth = await client.markets.get_market_depth(order.symbol)
        except Exception:  # pylint: disable=broad-exception-caught
            logger.warning("read failed; the order rests where it is", exc_info=True)
            before = set()
            continue
        if resting is None:
            logger.info("the order is over: %s", await why_it_ended(client, order.symbol, order_id))
            return 0
        state = Resting(Decimal(resting.limit_px), resting.expires_after or 0)
        is_same_size = Decimal(resting.qty or "0") == Decimal(order.qty)
        if state not in asked or not is_same_size or resting.post_only is False:
            # None of the states this chase asked for: leave the order to whoever changed it.
            logger.warning("somebody else changed the order; it rests at %s", resting.limit_px)
            return 1

        now = others_prices(depth, order.is_buy, own)
        price = next_price(now, before, order.is_buy, limit, state.price)
        before = now
        if price == state.price and state.expires_after - time.time() > RENEW_WHEN_LEFT_S:
            continue

        wanted = Resting(price, int(time.time()) + LIFETIME_S)
        asked.append(wanted)
        try:
            await client.modify_order(
                ModifyOrderParameters(
                    symbol=order.symbol,
                    is_buy=order.is_buy,
                    limit_px=wire(wanted.price),
                    qty=order.qty,
                    post_only=True,
                    expires_after=wanted.expires_after,
                    time_in_force=TimeInForce.GTT,
                    order_id=int(order_id),
                    client_order_id=order.client_order_id,
                )
            )
            logger.info("moved from %s to %s", wire(state.price), wire(price))
        except ApiException as exc:
            code = error_code(exc)
            if code in TRY_AGAIN or code in ORDER_IS_GONE or exc.status is None or exc.status >= 500:
                logger.info("not moved (%s); looking again", code)
                if code == "RATE_LIMITED_ERROR":
                    await asyncio.sleep(RATE_LIMIT_PAUSE_S)
                continue
            logger.error("the chase ends, the order rests at %s: %s %s", resting.limit_px, code, exc.body)
            return 1
        except Exception:  # pylint: disable=broad-exception-caught
            # No answer: the next check reads which of the states the order has.
            logger.warning("no answer to a modify; looking again", exc_info=True)


async def main(args: argparse.Namespace) -> int:
    is_buy = args.side == "buy"
    max_distance = Decimal(args.max_distance_pct) / 100
    if not 0 < max_distance <= Decimal("0.05"):
        logger.error("--max-distance-pct must be above 0 and at most 5")
        return 2

    async with ReyaTradingClient() as client:
        await client.start()
        definitions = {m.symbol: m for m in await client.reference.get_perp_market_definitions()}
        market = definitions.get(args.symbol)
        if market is None:
            logger.error("unknown perp market %s", args.symbol)
            return 2
        tick, step = Decimal(market.tick_size), Decimal(market.qty_step_size)
        qty = round_down(Decimal(args.qty), step)
        if qty < Decimal(market.min_order_qty):
            logger.error("%s is below the minimum order of %s", wire(qty), market.min_order_qty)
            return 2

        depth = await client.markets.get_market_depth(args.symbol)
        prices = others_prices(depth, is_buy, await client.get_open_orders())
        if not prices:
            logger.error("nobody rests on the %s side: no price to follow", "bid" if is_buy else "ask")
            return 1
        start = max(prices) if is_buy else min(prices)
        limit = furthest_price(start, is_buy, max_distance, tick)
        order = LimitOrderParameters(
            symbol=args.symbol,
            is_buy=is_buy,
            limit_px=wire(start),
            qty=wire(qty),
            time_in_force=TimeInForce.GTT,
            post_only=True,
            expires_after=int(time.time()) + LIFETIME_S,
            client_order_id=new_client_order_id(),
        )
        if not args.live:
            logger.info("DRY RUN, nothing sent. It would follow to %s at most: %s", wire(limit), order)
            return 0

        # Never sent twice: without an answer it may rest, and `send_entry` says how to look for it.
        response = await send_entry(client, order)
        if response is None:
            return 1
        logger.info("order %s rests at %s; following to %s at most", response.order_id, order.limit_px, wire(limit))
        try:
            return await chase(client, order, response.order_id, limit)
        except asyncio.CancelledError:
            logger.info("stopped: order %s rests at its last price and expires within an hour", response.order_id)
            raise


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--symbol", required=True, help="e.g. ETHRUSDPERP")
    parser.add_argument("--side", choices=["buy", "sell"], required=True)
    parser.add_argument("--qty", required=True, help="the order's total size, in the market's base token")
    parser.add_argument("--max-distance-pct", default="1", help="how far it may follow, in %% (at most 5)")
    parser.add_argument("--live", action="store_true", help="send the order (default: dry run)")
    return parser.parse_args(argv)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    try:
        sys.exit(asyncio.run(main(parse_args(sys.argv[1:]))))
    except KeyboardInterrupt:
        pass
