#!/usr/bin/env python3
"""
RPI (Retail Price Improvement) maker example: place, modify and cancel an RPI
quote, and watch the RPI depth view.

An RPI order is a post-only quote that rests in the market's separate RPI book.
Only RPI-eligible takers (retail flow) can trade against it, it never shows in
the public depth or best bid/offer, and it fills on chain as an ordinary
post-only maker fill. Only market-maker accounts may place RPI orders, and only
on perp markets whose definition has ``rpiEnabled``.

What this example does, on one perp market:

1. Checks the market's ``rpiEnabled`` and logs the account's RPI fields
   (``rpiEligible`` is about the account's TAKER orders; a market-maker account
   is never eligible, which does not stop it quoting RPI).
2. Subscribes to the ``/v2/market/{symbol}/depthRpi`` WebSocket channel and
   keeps a local copy of the view (seeded from the snapshot, updated with the
   absolute level diffs).
3. Reads ``GET /v2/market/{symbol}/depthRpi`` and picks a bid that improves the
   public best bid by up to ``--improve-ticks`` without crossing or locking
   either book (an RPI order may not reach the best opposite price of the
   public OR the RPI book).
4. Places the bid as a post-only GTC RPI order (``rpi=True``), modifies it one
   tick lower (``rpi`` is restated on every modify), then cancels it.

Dry run by default: it reads the market and prints the orders it would send.
Pass ``--live`` to send them. Use a test environment.

Requirements:
- CHAIN_ID: The chain ID (1729 for mainnet, 89346162 for testnet)
- PERP_ACCOUNT_ID_1: Your Reya PERP account ID (a market-maker account)
- PERP_PRIVATE_KEY_1: Your Ethereum private key
- PERP_WALLET_ADDRESS_1: Your wallet address
- REYA_WS_URL: The WebSocket URL (optional; defaults per CHAIN_ID)

Usage:
    python -m examples.rest_api.perps.rpi_maker_example [--symbol ETHRUSDPERP] [--improve-ticks 1] [--live]
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import threading
from decimal import ROUND_DOWN, Decimal

from dotenv import load_dotenv

from sdk.async_api.depth_rpi_snapshot import DepthRpiSnapshot as WsDepthRpiSnapshot
from sdk.async_api.market_depth_rpi_update_payload import MarketDepthRpiUpdatePayload
from sdk.async_api.subscribed_message_payload import SubscribedMessagePayload
from sdk.open_api.exceptions import ApiException
from sdk.open_api.models.time_in_force import TimeInForce
from sdk.reya_rest_api import ReyaTradingClient
from sdk.reya_rest_api.config import TradingConfig
from sdk.reya_rest_api.models.orders import LimitOrderParameters, ModifyOrderParameters
from sdk.reya_websocket import ReyaSocket, WebSocketMessage

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("reya.rpi_maker")

DEFAULT_SYMBOL = "ETHRUSDPERP"
WATCH_SECONDS = 5


class RpiDepthView:
    """Local copy of the ``depthRpi`` view: price -> (qty, rpiQty).

    ``qty`` is the total at the price (public plus RPI) and ``rpiQty`` the RPI
    part. Both are absolute in every update: overwrite the level, and drop it
    when ``qty`` is 0. Thread-safe: the socket thread writes, the main task reads.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.bids: dict[Decimal, tuple[Decimal, Decimal]] = {}
        self.asks: dict[Decimal, tuple[Decimal, Decimal]] = {}
        self.seeded = False

    def apply_snapshot(self, bids: list, asks: list) -> None:
        with self._lock:
            self.bids = {Decimal(lvl.px): (Decimal(lvl.qty), Decimal(lvl.rpi_qty)) for lvl in bids}
            self.asks = {Decimal(lvl.px): (Decimal(lvl.qty), Decimal(lvl.rpi_qty)) for lvl in asks}
            self.seeded = True

    def apply_update(self, bids: list, asks: list) -> None:
        with self._lock:
            for side, levels in ((self.bids, bids), (self.asks, asks)):
                for lvl in levels:
                    px, qty = Decimal(lvl.px), Decimal(lvl.qty)
                    if qty == 0:
                        side.pop(px, None)
                    else:
                        side[px] = (qty, Decimal(lvl.rpi_qty))

    def top(self) -> tuple[tuple[Decimal, Decimal, Decimal] | None, tuple[Decimal, Decimal, Decimal] | None]:
        """Best bid and best ask as ``(px, qty, rpiQty)``, or None for an empty side."""
        with self._lock:
            bid = max(self.bids) if self.bids else None
            ask = min(self.asks) if self.asks else None
            return (
                (bid, *self.bids[bid]) if bid is not None else None,
                (ask, *self.asks[ask]) if ask is not None else None,
            )


def best_public_bid(levels: list) -> Decimal | None:
    """Highest bid price that holds public quantity (``qty - rpiQty > 0``)."""
    prices = [Decimal(lvl.px) for lvl in levels if Decimal(lvl.qty) - Decimal(lvl.rpi_qty) > 0]
    return max(prices) if prices else None


def choose_rpi_bid_price(
    public_best_bid: Decimal | None, best_ask: Decimal | None, tick: Decimal, improve_ticks: int
) -> Decimal | None:
    """An RPI bid that improves the public best bid without crossing or locking.

    ``best_ask`` is the lowest ask of the ``depthRpi`` view, which merges the
    public and RPI books. That view hides crossed RPI asks (those at or below the
    public best bid), so a bid chosen here can still lock or cross a hidden RPI
    ask; the venue then refuses it with ``POST_ONLY_WOULD_CROSS_ERROR``, which is
    an expected outcome, not a bug. Returns None when the book is one-sided or there is no room inside
    the spread (an RPI order may join the public best bid on its own side, so
    the improvement shrinks to zero before it gives up).
    """
    if public_best_bid is None or best_ask is None or improve_ticks < 0:
        return None
    highest_allowed = best_ask - tick
    candidate = min(public_best_bid + tick * improve_ticks, highest_allowed)
    candidate = (candidate / tick).to_integral_value(rounding=ROUND_DOWN) * tick
    if candidate <= 0 or candidate >= best_ask or candidate < public_best_bid:
        return None
    return candidate


def make_socket(view: RpiDepthView, symbol: str, connected: threading.Event) -> ReyaSocket:
    channel = f"/v2/market/{symbol}/depthRpi"

    def on_open(ws: ReyaSocket) -> None:
        ws.market.depth_rpi(symbol).subscribe()
        connected.set()

    def on_message(_ws: object, message: WebSocketMessage) -> None:
        if isinstance(message, SubscribedMessagePayload) and message.channel == channel and message.contents:
            snapshot = WsDepthRpiSnapshot.model_validate(message.contents)
            view.apply_snapshot(snapshot.bids, snapshot.asks)
            logger.info(f"📸 depthRpi snapshot: {len(snapshot.bids)} bids / {len(snapshot.asks)} asks")
        elif isinstance(message, MarketDepthRpiUpdatePayload):
            view.apply_update(message.data.bids, message.data.asks)
            bid, ask = view.top()
            logger.info(f"📈 depthRpi top: bid={bid} ask={ask}  (px, qty, rpiQty)")

    return ReyaSocket(on_open=on_open, on_message=on_message)


async def run(symbol: str, improve_ticks: int, live: bool) -> None:
    load_dotenv()
    config = TradingConfig.from_env()

    async with ReyaTradingClient(config=config) as client:
        await client.start()

        definitions = await client.reference.get_perp_market_definitions()
        market = next((m for m in definitions if m.symbol == symbol), None)
        if market is None:
            raise SystemExit(f"{symbol} is not a perp market")
        if not market.rpi_enabled:
            logger.warning(f"⚠️ {symbol} does not have rpiEnabled: an RPI order returns RPI_MARKET_DISABLED_ERROR")
        tick = Decimal(market.tick_size)
        qty = market.min_order_qty

        for account in await client.get_accounts():
            if account.account_id == config.account_id:
                logger.info(
                    f"Account {account.account_id}: rpiEligible={account.rpi_eligible} "
                    f"rpiIneligibleReason={account.rpi_ineligible_reason} "
                    "(taker eligibility; market-maker accounts quote RPI but are never eligible)"
                )

        view = RpiDepthView()
        connected = threading.Event()
        socket = make_socket(view, symbol, connected)
        socket.connect()
        if not connected.wait(timeout=10):
            logger.warning("WebSocket did not connect within 10s; continuing with REST only")

        resting_order_id: str | None = None
        try:
            depth = await client.markets.get_market_depth_rpi(symbol)
            public_bid = best_public_bid(depth.bids)
            best_ask = min((Decimal(lvl.px) for lvl in depth.asks), default=None)
            price = choose_rpi_bid_price(public_bid, best_ask, tick, improve_ticks)
            logger.info(f"Public best bid {public_bid}, best ask across both books {best_ask}, tick {tick}")
            if price is None:
                raise SystemExit("No room for a non-crossing RPI bid (one-sided book or a one-tick spread)")

            create = LimitOrderParameters(
                symbol=symbol,
                is_buy=True,
                limit_px=str(price),
                qty=qty,
                time_in_force=TimeInForce.GTC,
                post_only=True,
                rpi=True,
            )
            if not live:
                payload, _ = client.build_create_limit_order_payload(create)
                logger.info(f"DRY RUN: would send createOrder {payload}")
                await asyncio.sleep(WATCH_SECONDS)
                return

            created = await client.create_limit_order(create)
            resting_order_id = created.order_id
            logger.info(f"✅ RPI bid placed: order {created.order_id} status {created.status} at {price}")
            await asyncio.sleep(WATCH_SECONDS)

            if created.order_id is not None:
                new_price = price - tick
                modified = await client.modify_order(
                    ModifyOrderParameters(
                        symbol=symbol,
                        is_buy=True,
                        limit_px=str(new_price),
                        qty=qty,
                        post_only=True,
                        expires_after=None,
                        time_in_force=TimeInForce.GTC,
                        order_id=int(created.order_id),
                        rpi=True,  # restated: omitting it would be refused for an RPI order
                    )
                )
                logger.info(f"✏️ RPI bid modified to {new_price}: status {modified.status}")
                await asyncio.sleep(WATCH_SECONDS)

                cancelled = await client.cancel_order(
                    symbol=symbol, account_id=config.account_id, order_id=created.order_id
                )
                resting_order_id = None
                logger.info(f"🗑️ RPI bid cancelled: status {cancelled.status}")
        except ApiException as exc:
            # RPI_NOT_PERMITTED_ERROR, RPI_MARKET_DISABLED_ERROR, INVALID_RPI_ERROR and
            # POST_ONLY_WOULD_CROSS_ERROR arrive here with the API's message.
            logger.error(f"❌ API error: {exc}")
        finally:
            if live and resting_order_id is not None:
                # Best effort: never leave a live RPI quote behind after an error or Ctrl-C.
                try:
                    await client.cancel_order(symbol=symbol, account_id=config.account_id, order_id=resting_order_id)
                    logger.info(f"🗑️ RPI bid {resting_order_id} cancelled during cleanup")
                except Exception as exc:  # pylint: disable=broad-except
                    logger.error(f"❌ Could not cancel RPI bid {resting_order_id}: {exc}")
            socket.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--symbol", default=DEFAULT_SYMBOL, help="perp symbol (default: %(default)s)")
    parser.add_argument("--improve-ticks", type=int, default=1, help="ticks above the public best bid")
    parser.add_argument("--live", action="store_true", help="send the orders (default: dry run)")
    args = parser.parse_args()
    asyncio.run(run(args.symbol, args.improve_ticks, args.live))


if __name__ == "__main__":
    main()
