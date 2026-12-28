"""Offline tests for the TWAP example: when it says that a TWAP has ended, and what an interrupt leaves behind."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import asyncio
import logging
from importlib import import_module

import pytest

from sdk.open_api.models.order_status import OrderStatus

pytestmark = pytest.mark.offline

EXAMPLE = import_module("examples.rest_api.perps.twap")
ACCOUNT = 12345


def _order(status: OrderStatus, **overrides: Any) -> SimpleNamespace:
    fields = {
        "account_id": ACCOUNT,
        "symbol": EXAMPLE.SYMBOL,
        "order_id": "7",
        "status": status,
        "qty": "0.05",
        "cum_qty": "0.01",
        "avg_fill_px": "2500",
        "cancel_reason": None,
        "cancel_reason_message": None,
    }
    return SimpleNamespace(**{**fields, **overrides})


class _Exchange:
    """Answers each read with the next thing scripted for it, and the last one from then on."""

    def __init__(self, open_orders: list[list], history: list[list], create_seconds: float = 0) -> None:
        self.config = SimpleNamespace(account_id=ACCOUNT)
        self._open_orders = open_orders
        self._history = history
        self._create_seconds = create_seconds
        self.created: list[Any] = []
        self.cancelled: list[str] = []

    @staticmethod
    def _next(script: list[list]) -> list:
        return script.pop(0) if len(script) > 1 else script[0]

    async def get_open_orders(self) -> list:
        return self._next(self._open_orders)

    async def get_order_history(self) -> SimpleNamespace:
        return SimpleNamespace(data=self._next(self._history))

    async def create_twap_order(self, params: Any) -> SimpleNamespace:
        await asyncio.sleep(self._create_seconds)
        self.created.append(params)
        return SimpleNamespace(order_id="7", status=OrderStatus.OPEN)

    async def cancel_order(self, order_id: str, **_where: Any) -> None:
        self.cancelled.append(order_id)


@pytest.fixture(autouse=True)
def _quick(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setattr(EXAMPLE, "POLL_SECS", 0.001)
    monkeypatch.setattr(EXAMPLE, "GIVE_UP_SECS", 0.05)
    caplog.set_level(logging.INFO)


RUNNING = _order(OrderStatus.OPEN)
FILLED = _order(OrderStatus.FILLED, cum_qty="0.05")


@pytest.mark.asyncio
async def test_a_twap_that_is_not_listed_yet_has_not_ended(caplog: pytest.LogCaptureFixture) -> None:
    exchange = _Exchange(open_orders=[[], [], [RUNNING], []], history=[[], [RUNNING], [FILLED]])

    await EXAMPLE.follow(exchange, "7")

    messages = [record.message for record in caplog.records]
    assert messages == ["traded 0.01 of 0.05, average price 2500", "ended FILLED: traded 0.05 of 0.05"]


@pytest.mark.parametrize("other", [{"order_id": "8"}, {"symbol": "BTCRUSDPERP"}, {"account_id": 1}])
@pytest.mark.asyncio
async def test_the_end_of_another_order_is_not_the_end_of_this_one(
    other: dict, caplog: pytest.LogCaptureFixture
) -> None:
    """The order id alone is not enough: another market can have the same one."""
    exchange = _Exchange(open_orders=[[]], history=[[_order(OrderStatus.CANCELLED, **other)]])

    await asyncio.wait_for(EXAMPLE.follow(exchange, "7"), timeout=5)

    assert [record.levelname for record in caplog.records] == ["WARNING"]
    assert "unknown" in caplog.text and "may still be running" in caplog.text


@pytest.mark.parametrize("create_seconds", [0.05, 0], ids=["while the create is on its way", "while it runs"])
@pytest.mark.asyncio
async def test_an_interrupt_cancels_the_twap(create_seconds: float) -> None:
    exchange = _Exchange(open_orders=[[RUNNING]], history=[[]], create_seconds=create_seconds)

    running = asyncio.create_task(EXAMPLE.run(exchange, "params"))
    await asyncio.sleep(0.01)
    assert bool(exchange.created) == (create_seconds == 0)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running

    assert exchange.created == ["params"] and exchange.cancelled == ["7"]
