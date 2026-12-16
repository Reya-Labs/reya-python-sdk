# pylint: disable=protected-access
"""RPI (Retail Price Improvement) read side, regenerated from specs 3.8.0.

Offline: parses wire-shaped frames and REST bodies into the generated models
and through ``ReyaSocket._parse_message``:

- ``Order.rpi`` (REST and WebSocket), ``Fill.isRpi``, ``PerpExecution.isRpi``;
- ``Account.rpiEligible`` / ``rpiIneligibleReason`` (an unknown future reason
  parses as UNKNOWN), ``MarketDefinition.rpiEnabled``;
- the RPI error codes and the ``RPI_DISABLED`` cancel reason;
- ``GET /v2/market/{symbol}/depthRpi`` (``DepthRpiSnapshot`` of ``RpiLevel``)
  and the ``/v2/market/{symbol}/depthRpi`` channel: the snapshot on subscribe,
  the update frames, and the subscription resource;
- the pure helpers of examples/rest_api/perps/rpi_maker_example.py.
"""

from __future__ import annotations

from typing import Any

import inspect
import json
from decimal import Decimal
from importlib import import_module
from unittest.mock import MagicMock

import pytest

from sdk.async_api.cancel_reason import CancelReason as WsCancelReason
from sdk.async_api.depth_rpi_snapshot import DepthRpiSnapshot as WsDepthRpiSnapshot
from sdk.async_api.fill import Fill as WsFill
from sdk.async_api.market_depth_rpi_subscribed_payload import MarketDepthRpiSubscribedPayload
from sdk.async_api.market_depth_rpi_update_payload import MarketDepthRpiUpdatePayload
from sdk.async_api.market_depth_update_payload import MarketDepthUpdatePayload
from sdk.async_api.order import Order as WsOrder
from sdk.async_api.order_change_update_payload import OrderChangeUpdatePayload
from sdk.async_api.perp_execution import PerpExecution as WsPerpExecution
from sdk.async_api.subscribed_message_payload import SubscribedMessagePayload
from sdk.async_exec_api.cancel_reason import CancelReason as WsExecCancelReason
from sdk.async_exec_api.request_error_code import RequestErrorCode as WsExecRequestErrorCode
from sdk.open_api.api.market_data_api import MarketDataApi
from sdk.open_api.models.account import Account
from sdk.open_api.models.cancel_reason import CancelReason
from sdk.open_api.models.depth_rpi_snapshot import DepthRpiSnapshot
from sdk.open_api.models.market_definition import MarketDefinition
from sdk.open_api.models.order import Order
from sdk.open_api.models.perp_execution import PerpExecution
from sdk.open_api.models.request_error_code import RequestErrorCode
from sdk.open_api.models.rpi_ineligible_reason import RpiIneligibleReason
from sdk.reya_websocket.config import WebSocketConfig
from sdk.reya_websocket.socket import ReyaSocket

pytestmark = pytest.mark.offline

# Imported by name, like the other example tests: `examples/` is not a package
# mypy follows, so a static import would list the file twice.
EXAMPLE = import_module("examples.rest_api.perps.rpi_maker_example")
RpiDepthView = EXAMPLE.RpiDepthView
best_public_bid = EXAMPLE.best_public_bid
choose_rpi_bid_price = EXAMPLE.choose_rpi_bid_price

SYMBOL = "ETHRUSDPERP"
DEPTH_RPI_CHANNEL = f"/v2/market/{SYMBOL}/depthRpi"
RPI_ERROR_CODES = {"RPI_NOT_PERMITTED_ERROR", "RPI_MARKET_DISABLED_ERROR", "INVALID_RPI_ERROR"}


def _socket() -> ReyaSocket:
    return ReyaSocket(config=WebSocketConfig(url="wss://example.invalid"))


def _order(**overrides: Any) -> dict[str, Any]:
    order: dict[str, Any] = {
        "exchangeId": 2,
        "symbol": SYMBOL,
        "accountId": 12345,
        "orderId": "490346525705109504",
        "qty": "1",
        "execQty": "0",
        "cumQty": "0",
        "side": "B",
        "limitPx": "2500",
        "orderType": "LIMIT",
        "timeInForce": "GTC",
        "postOnly": True,
        "status": "OPEN",
        "createdAt": 1745000000,
        "lastUpdateAt": 1745000001,
    }
    order.update(overrides)
    return order


def _perp_execution(**overrides: Any) -> dict[str, Any]:
    execution: dict[str, Any] = {
        "exchangeId": 2,
        "symbol": SYMBOL,
        "takerAccountId": 12345,
        "makerAccountId": 67890,
        "takerOrderId": "490346525705109504",
        "makerOrderId": "490346525705109505",
        "qty": "1",
        "side": "B",
        "price": "2500",
        "takerFee": "0.5",
        "type": "ORDER_MATCH",
        "timestamp": 1745000000,
        "sequenceNumber": 99,
        "fillId": "9001",
    }
    execution.update(overrides)
    return execution


def _market_definition(**overrides: Any) -> dict[str, Any]:
    definition: dict[str, Any] = {
        "symbol": SYMBOL,
        "marketId": 1,
        "minOrderQty": "0.001",
        "qtyStepSize": "0.001",
        "tickSize": "0.01",
        "liquidationMarginParameter": "0.01",
        "initialMarginParameter": "0.02",
        "imMultiplier": "2",
        "maxLeverage": 50,
        "oiCap": "120",
    }
    definition.update(overrides)
    return definition


def _levels(*rows: tuple[str, str, str]) -> list[dict[str, str]]:
    return [{"px": px, "qty": qty, "rpiQty": rpi_qty} for px, qty, rpi_qty in rows]


def _depth_rpi_snapshot() -> dict[str, Any]:
    return {
        "symbol": SYMBOL,
        "updatedAt": 1745000000123,
        "type": "SNAPSHOT",
        "bids": _levels(("2500.02", "1.5", "1.5"), ("2500.00", "3", "1")),
        "asks": _levels(("2500.05", "2", "0"), ("2500.10", "4", "2.5")),
    }


# --- orders, fills, executions ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("model", [Order, WsOrder])
def test_order_rpi_parses_and_defaults_to_absent(model: Any) -> None:
    rpi_order = model.from_dict(_order(rpi=True)) if model is Order else model.model_validate(_order(rpi=True))
    plain = model.from_dict(_order()) if model is Order else model.model_validate(_order())
    assert rpi_order is not None and plain is not None
    assert rpi_order.rpi is True
    assert plain.rpi is None


@pytest.mark.parametrize("model", [PerpExecution, WsPerpExecution])
def test_perp_execution_is_rpi(model: Any) -> None:
    def parse(payload: dict[str, Any]) -> Any:
        return model.from_dict(payload) if model is PerpExecution else model.model_validate(payload)

    assert parse(_perp_execution(isRpi=True)).is_rpi is True
    assert parse(_perp_execution(isRpi=False)).is_rpi is False
    assert parse(_perp_execution()).is_rpi is None  # best effort: absent means unknown


def test_ws_fill_is_rpi() -> None:
    fill = {
        "exchangeId": 2,
        "symbol": SYMBOL,
        "fillId": "9001",
        "takerAccountId": 12345,
        "makerAccountId": 67890,
        "takerOrderId": "1",
        "makerOrderId": "2",
        "side": "B",
        "qty": "1",
        "price": "2500",
        "timestamp": 1745000000,
    }
    assert WsFill.model_validate({**fill, "isRpi": True}).is_rpi is True
    assert WsFill.model_validate(fill).is_rpi is None


def test_rest_order_round_trips_rpi() -> None:
    order = Order.from_dict(_order(rpi=True))
    assert order is not None
    assert order.to_dict()["rpi"] is True


# --- accounts and markets ---------------------------------------------------------------------------------------------


def test_account_rpi_eligibility() -> None:
    eligible = Account.from_dict({"accountId": 1, "name": "Main", "type": "MAINPERP", "rpiEligible": True})
    assert eligible is not None
    assert eligible.rpi_eligible is True
    assert eligible.rpi_ineligible_reason is None

    for reason in ("MARKET_MAKER", "RATE_LIMIT_PROFILE", "MARKOUT", "OPS"):
        account = Account.from_dict(
            {"accountId": 2, "name": "MM", "type": "MAINPERP", "rpiEligible": False, "rpiIneligibleReason": reason}
        )
        assert account is not None
        assert account.rpi_eligible is False
        assert account.rpi_ineligible_reason == RpiIneligibleReason(reason)

    unknown = Account.from_dict({"accountId": 3, "name": "Main", "type": "MAINPERP"})
    assert unknown is not None
    assert unknown.rpi_eligible is None  # absent: eligibility unknown


def test_a_future_rpi_ineligible_reason_parses_as_unknown() -> None:
    account = Account.from_dict(
        {"accountId": 2, "name": "MM", "type": "MAINPERP", "rpiEligible": False, "rpiIneligibleReason": "NEW_REASON"}
    )
    assert account is not None
    assert account.rpi_ineligible_reason is RpiIneligibleReason.UNKNOWN


def test_market_definition_rpi_enabled() -> None:
    enabled = MarketDefinition.from_dict(_market_definition(rpiEnabled=True))
    absent = MarketDefinition.from_dict(_market_definition())
    assert enabled is not None and enabled.rpi_enabled is True
    assert absent is not None and absent.rpi_enabled is None  # absent means false


# --- error codes and cancel reasons -----------------------------------------------------------------------------------


def test_rpi_error_codes_on_rest_and_ws_exec() -> None:
    assert RPI_ERROR_CODES <= {code.value for code in RequestErrorCode}
    assert RPI_ERROR_CODES <= {code.value for code in WsExecRequestErrorCode}


@pytest.mark.parametrize("enum", [CancelReason, WsCancelReason, WsExecCancelReason])
def test_rpi_disabled_cancel_reason(enum: Any) -> None:
    assert enum("RPI_DISABLED").value == "RPI_DISABLED"


def test_ws_order_change_cancelled_rpi_disabled_parses() -> None:
    frame = {
        "type": "channel_data",
        "timestamp": 1745000000123,
        "channel": "/v2/wallet/0x1111111111111111111111111111111111111111/orderChanges",
        "data": [_order(rpi=True, status="CANCELLED", cancelReason="RPI_DISABLED")],
    }
    message = _socket()._parse_message(frame)
    assert isinstance(message, OrderChangeUpdatePayload)
    order = message.data[0]
    assert order.rpi is True
    assert order.cancel_reason == WsCancelReason.RPI_DISABLED


# --- REST depthRpi ----------------------------------------------------------------------------------------------------


def test_rest_depth_rpi_snapshot_parses() -> None:
    snapshot = DepthRpiSnapshot.from_json(json.dumps(_depth_rpi_snapshot()))
    assert snapshot is not None
    assert snapshot.bids[0].px == "2500.02"
    assert snapshot.bids[0].rpi_qty == "1.5"
    assert snapshot.asks[1].qty == "4"
    assert snapshot.to_dict()["asks"][1]["rpiQty"] == "2.5"


@pytest.mark.parametrize(
    "method_name",
    ["get_market_depth_rpi", "get_market_depth_rpi_with_http_info", "get_market_depth_rpi_without_preload_content"],
)
def test_depth_rpi_matches_the_depth_call_shape(method_name: str) -> None:
    """Like ``get_market_depth``: the second positional argument is the request
    timeout and ``limit`` is keyword-only."""
    signature = inspect.signature(getattr(MarketDataApi, method_name))
    bound = signature.bind(None, SYMBOL, 5.0, limit=10)
    assert bound.arguments["_request_timeout"] == 5.0
    assert bound.arguments["limit"] == 10
    assert signature.parameters["limit"].kind is inspect.Parameter.KEYWORD_ONLY


# --- WebSocket depthRpi -----------------------------------------------------------------------------------------------


def test_ws_depth_rpi_update_parses_to_its_own_payload() -> None:
    frame = {
        "type": "channel_data",
        "timestamp": 1745000000456,
        "channel": DEPTH_RPI_CHANNEL,
        "data": {
            "symbol": SYMBOL,
            "updatedAt": 1745000000456,
            "type": "UPDATE",
            "bids": _levels(("2500.02", "0", "0")),
            "asks": _levels(("2500.04", "0.5", "0.5")),
        },
    }
    message = _socket()._parse_message(frame)
    assert isinstance(message, MarketDepthRpiUpdatePayload)
    assert message.data.bids[0].qty == "0"
    assert message.data.asks[0].rpi_qty == "0.5"


def test_ws_public_depth_still_parses_to_the_public_payload() -> None:
    frame = {
        "type": "channel_data",
        "timestamp": 1745000000456,
        "channel": f"/v2/market/{SYMBOL}/depth",
        "data": {"symbol": SYMBOL, "updatedAt": 1, "type": "UPDATE", "bids": [{"px": "1", "qty": "1"}], "asks": []},
    }
    assert isinstance(_socket()._parse_message(frame), MarketDepthUpdatePayload)


def test_ws_depth_rpi_subscribed_snapshot() -> None:
    """The subscribe confirmation carries the snapshot in ``contents``; it parses
    as the generic subscribed payload (like public depth) and its contents as a
    ``DepthRpiSnapshot``, or the whole frame as ``MarketDepthRpiSubscribedPayload``."""
    frame = {"type": "subscribed", "channel": DEPTH_RPI_CHANNEL, "contents": _depth_rpi_snapshot()}
    message = _socket()._parse_message(frame)
    assert isinstance(message, SubscribedMessagePayload)
    assert message.contents is not None
    snapshot = WsDepthRpiSnapshot.model_validate(message.contents)
    assert [lvl.rpi_qty for lvl in snapshot.bids] == ["1.5", "1"]

    typed = MarketDepthRpiSubscribedPayload.model_validate(frame)
    assert typed.contents.asks[0].px == "2500.05"


def test_depth_rpi_subscription_sends_the_channel() -> None:
    socket = _socket()
    socket.send = MagicMock()
    subscription = socket.market.depth_rpi(SYMBOL)
    assert subscription.path == DEPTH_RPI_CHANNEL

    subscription.subscribe()
    sent = json.loads(socket.send.call_args.args[0])
    assert sent == {"type": "subscribe", "channel": DEPTH_RPI_CHANNEL, "batched": False}
    assert DEPTH_RPI_CHANNEL in socket.active_subscriptions

    subscription.unsubscribe()
    sent = json.loads(socket.send.call_args.args[0])
    assert sent == {"type": "unsubscribe", "channel": DEPTH_RPI_CHANNEL}
    assert DEPTH_RPI_CHANNEL not in socket.active_subscriptions


# --- example helpers --------------------------------------------------------------------------------------------------


def test_example_depth_view_applies_absolute_updates() -> None:
    snapshot = WsDepthRpiSnapshot.model_validate(_depth_rpi_snapshot())
    view = RpiDepthView()
    view.apply_snapshot(snapshot.bids, snapshot.asks)
    bid, ask = view.top()
    assert bid == (Decimal("2500.02"), Decimal("1.5"), Decimal("1.5"))
    assert ask == (Decimal("2500.05"), Decimal("2"), Decimal("0"))

    update = MarketDepthRpiUpdatePayload.model_validate(
        {
            "type": "channel_data",
            "timestamp": 1,
            "channel": DEPTH_RPI_CHANNEL,
            "data": {
                "symbol": SYMBOL,
                "updatedAt": 2,
                "type": "UPDATE",
                "bids": _levels(("2500.02", "0", "0"), ("2500.00", "2", "0")),
                "asks": _levels(("2500.04", "0.3", "0.3")),
            },
        }
    )
    view.apply_update(update.data.bids, update.data.asks)
    bid, ask = view.top()
    assert bid == (Decimal("2500.00"), Decimal("2"), Decimal("0"))  # qty 0 deleted 2500.02, 2500.00 overwritten
    assert ask == (Decimal("2500.04"), Decimal("0.3"), Decimal("0.3"))


def test_example_best_public_bid_skips_rpi_only_levels() -> None:
    snapshot = WsDepthRpiSnapshot.model_validate(_depth_rpi_snapshot())
    # 2500.02 holds only RPI quantity; 2500.00 holds 2 public.
    assert best_public_bid(snapshot.bids) == Decimal("2500.00")
    assert best_public_bid([]) is None


@pytest.mark.parametrize(
    "public_bid,best_ask,improve,expected",
    [
        ("2500.00", "2500.05", 1, "2500.01"),
        ("2500.00", "2500.05", 10, "2500.04"),  # capped one tick under the best ask: never locks
        ("2500.00", "2500.01", 3, "2500.00"),  # one-tick spread: joins the public best bid
        ("2500.00", "2500.00", 1, None),  # locked book: no room
        (None, "2500.05", 1, None),
        ("2500.00", None, 1, None),
    ],
)
def test_example_rpi_bid_never_crosses_or_locks(public_bid: Any, best_ask: Any, improve: int, expected: Any) -> None:
    price = choose_rpi_bid_price(
        Decimal(public_bid) if public_bid else None,
        Decimal(best_ask) if best_ask else None,
        Decimal("0.01"),
        improve,
    )
    assert price == (Decimal(expected) if expected else None)
    if price is not None:
        assert price < Decimal(best_ask)
