"""Offline tests for the chase example: the price it follows, its limits, and when it ends."""

from __future__ import annotations

from types import SimpleNamespace

from decimal import Decimal
from importlib import import_module

import pytest

from sdk.open_api.exceptions import ApiException
from sdk.open_api.models.order_type import OrderType
from sdk.open_api.models.time_in_force import TimeInForce
from sdk.reya_rest_api.models.orders import LimitOrderParameters

pytestmark = pytest.mark.offline

CHASE = import_module("examples.strategies.chase_limit_order")

SYMBOL = "ETHRUSDPERP"


def _prices(*prices: str) -> set[Decimal]:
    return {Decimal(price) for price in prices}


def _next(now: set[Decimal], before: set[Decimal], current: str = "100", is_buy: bool = True, limit: str = "101"):
    return CHASE.next_price(now, before, is_buy, Decimal(limit), Decimal(current))


def test_joins_the_best_price_that_was_there_at_both_checks():
    assert _next(_prices("100", "100.5"), _prices("100", "100.5")) == Decimal("100.5")
    assert _next(_prices("100", "100.5"), _prices("100")) == Decimal("100")
    assert _next(_prices("99"), _prices("99")) == Decimal("99")
    assert _next(_prices("100", "99.5"), _prices("99.5", "100"), is_buy=False, limit="99") == Decimal("99.5")


def test_never_goes_past_the_furthest_price_and_stays_without_company():
    assert _next(_prices("102"), _prices("102")) == Decimal("101")
    assert _next(_prices("98"), _prices("98"), is_buy=False, limit="99") == Decimal("99")
    assert _next(set(), _prices("100")) == Decimal("100")


def test_the_furthest_price_is_on_the_tick_and_within_the_distance():
    tick, one_percent = Decimal("0.1"), Decimal("0.01")
    assert CHASE.furthest_price(Decimal("3412.4"), True, one_percent, tick) == Decimal("3446.5")
    assert CHASE.furthest_price(Decimal("3412.4"), False, one_percent, tick) == Decimal("3378.3")


def _own(**changes) -> SimpleNamespace:
    """A buy LIMIT of 1 at 100, as `openOrders` answers it."""
    plain = {
        "cum_qty": "0",
        "limit_px": "100",
        "order_type": OrderType.LIMIT,
        "qty": "1",
        "side": SimpleNamespace(value="B"),
        "symbol": SYMBOL,
        "trigger_px": None,
        "triggered": False,
    }
    return SimpleNamespace(**{**plain, **changes})


@pytest.mark.parametrize(
    ("own", "in_the_book"),
    [
        (_own(), True),
        (_own(trigger_px="101"), False),
        (_own(trigger_px="101", triggered=None), False),
        (_own(trigger_px="101", triggered=True), True),
        (_own(order_type=OrderType.STOP_LOSS, trigger_px="101"), False),
        (_own(order_type=OrderType.STOP_LOSS, trigger_px="101", triggered=True), True),
        (_own(order_type=OrderType.TWAP), False),
    ],
)
def test_leaves_out_own_orders_only_if_they_are_in_the_book(own: SimpleNamespace, in_the_book: bool):
    bids = [SimpleNamespace(px="100", qty="1"), SimpleNamespace(px="99", qty="1")]
    depth = SimpleNamespace(asks=[], bids=bids, symbol=SYMBOL)
    assert CHASE.others_prices(depth, True, [own]) == (_prices("99") if in_the_book else _prices("99", "100"))


class _Venue:
    """One order in one book: just enough of the client for the loop."""

    def __init__(self) -> None:
        self.bids = {"100": "2"}
        self.order = SimpleNamespace(
            cancel_reason=None,
            cum_qty="0",
            expires_after=None,
            limit_px="100",
            order_id="7",
            order_type=OrderType.LIMIT,
            post_only=True,
            qty="1",
            side=SimpleNamespace(value="B"),
            status=SimpleNamespace(value="OPEN"),
            symbol=SYMBOL,
            trigger_px=None,
            triggered=False,
        )
        self.modifies: list = []
        self.refusal: Exception | None = None
        self.markets = self

    async def get_open_orders(self):
        # An order of another market has the same ID: they are unique per market only.
        other = SimpleNamespace(**{**vars(self.order), "limit_px": "3", "symbol": "SOLRUSDPERP"})
        other.status = SimpleNamespace(value="OPEN")
        return [other, self.order] if self.order.status.value == "OPEN" else [other]

    async def get_order_history(self):
        return SimpleNamespace(data=[self.order])

    async def get_market_depth(self, symbol: str):
        levels = {price: Decimal(qty) for price, qty in self.bids.items()}
        levels[self.order.limit_px] = levels.get(self.order.limit_px, Decimal(0)) + Decimal(self.order.qty)
        bids = [SimpleNamespace(px=price, qty=str(qty)) for price, qty in levels.items()]
        return SimpleNamespace(asks=[], bids=bids, symbol=symbol)

    async def modify_order(self, params):
        self.modifies.append(params)
        if self.refusal:
            raise self.refusal
        self.order.limit_px, self.order.expires_after = params.limit_px, params.expires_after


async def _run(monkeypatch, venue: _Venue, steps: list) -> int:
    """Runs the loop, with one step of the script at each of its waits."""

    async def next_step(_seconds: float) -> None:
        steps.pop(0)()

    monkeypatch.setattr(CHASE.asyncio, "sleep", next_step)
    monkeypatch.setattr(CHASE.time, "time", lambda: 1_800_000_000.0)
    venue.order.expires_after = 1_800_003_600
    order = LimitOrderParameters(
        symbol=SYMBOL,
        is_buy=True,
        limit_px="100",
        qty="1",
        time_in_force=TimeInForce.GTT,
        post_only=True,
        expires_after=1_800_003_600,
        client_order_id=9,
    )
    exit_code: int = await CHASE.chase(venue, order, "7", Decimal("101"))
    return exit_code


def _wait() -> None:
    """A step in which nothing happens."""


async def test_follows_with_the_whole_order_restated_until_it_fills(monkeypatch):
    venue = _Venue()

    def moves():
        venue.bids = {"100.5": "2"}

    def fills():
        venue.order.status.value = "FILLED"

    assert await _run(monkeypatch, venue, [_wait, moves, _wait, _wait, fills]) == 0
    assert len(venue.modifies) == 1
    sent = venue.modifies[0]
    assert (sent.limit_px, sent.qty, sent.post_only, sent.order_id, sent.client_order_id) == ("100.5", "1", True, 7, 9)
    assert sent.time_in_force is TimeInForce.GTT and sent.expires_after == 1_800_003_600


@pytest.mark.parametrize(("field", "value"), [("limit_px", "95"), ("qty", "0.5"), ("post_only", False)])
async def test_ends_when_somebody_else_changed_the_order(monkeypatch, field: str, value: object):
    venue = _Venue()

    def changes():
        setattr(venue.order, field, value)

    assert await _run(monkeypatch, venue, [_wait, changes]) == 1
    assert not venue.modifies


@pytest.mark.parametrize(
    "failure",
    [
        TimeoutError(),
        ApiException(status=503),
        ApiException(status=400, body='{"error": "ORDER_OUTCOME_UNKNOWN_ERROR"}'),
        ApiException(status=400, body='{"error": "POST_ONLY_WOULD_CROSS_ERROR"}'),
    ],
)
async def test_a_placement_that_failed_is_not_sent_again_nor_followed(monkeypatch, failure: Exception):
    sent = []

    class Client(_Venue):
        """The venue, with what `main` reads before it places the order."""

        def __init__(self) -> None:
            super().__init__()
            self.order.status.value = "CANCELLED"
            self.reference = self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def start(self):
            """Nothing to connect to."""

        async def get_perp_market_definitions(self):
            return [SimpleNamespace(min_order_qty="0.01", qty_step_size="0.01", symbol=SYMBOL, tick_size="0.1")]

        async def create_limit_order(self, params):
            sent.append(params)
            raise failure

    async def never(*_args):
        raise AssertionError("it follows an order it does not know")

    monkeypatch.setattr(CHASE, "ReyaTradingClient", Client)
    monkeypatch.setattr(CHASE, "chase", never)
    args = CHASE.parse_args(["--symbol", SYMBOL, "--side", "buy", "--qty", "1", "--live"])
    assert await CHASE.main(args) == 1
    assert len(sent) == 1


@pytest.mark.parametrize(("code", "ends"), [("POST_ONLY_WOULD_CROSS_ERROR", False), ("ACCOUNT_SUSPENDED_ERROR", True)])
async def test_a_refusal_ends_it_only_when_it_would_come_again(monkeypatch, code: str, ends: bool):
    venue = _Venue()
    venue.refusal = ApiException(status=400, body=f'{{"error": "{code}"}}')

    def moves():
        venue.bids = {"100.5": "2"}

    def fills():
        venue.order.status.value = "FILLED"

    assert await _run(monkeypatch, venue, [moves, _wait, _wait, fills]) == (1 if ends else 0)
    assert len(venue.modifies) == (1 if ends else 2)
