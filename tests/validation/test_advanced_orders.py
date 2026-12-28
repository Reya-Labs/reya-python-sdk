# pylint: disable=protected-access,redefined-outer-name
"""Stops with a size, stops placed together with an order, orders that wait for a price, and TWAPs.

Offline: builds payloads with a fixed key and a hand-seeded market map. Each signature is
checked the way the API checks it: the signed order is put together again from the wire
payload alone, and must recover to the signer.
"""

from __future__ import annotations

from typing import Any

from collections.abc import Awaitable, Callable
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from unittest.mock import patch

import pytest
from eth_account import Account
from eth_account.messages import encode_typed_data

from sdk.async_exec_api.create_order_request import CreateOrderRequest as WsExecCreateOrderRequest
from sdk.open_api.models.create_order_request import CreateOrderRequest
from sdk.open_api.models.create_order_response import CreateOrderResponse
from sdk.open_api.models.limit_modify_order_request import LimitModifyOrderRequest
from sdk.open_api.models.order import Order
from sdk.open_api.models.order_type import OrderType
from sdk.open_api.models.time_in_force import TimeInForce
from sdk.open_api.models.trigger_direction import TriggerDirection
from sdk.open_api.models.trigger_modify_order_request import TriggerModifyOrderRequest
from sdk.reya_rest_api import ReyaTradingClient, StopsUnconfirmedError
from sdk.reya_rest_api.auth.signatures import _ORDER_DETAILS_TYPE, FULL_POSITION_STOP_SENTINEL
from sdk.reya_rest_api.config import TradingConfig
from sdk.reya_rest_api.models import (
    AttachedTriggerParameters,
    LimitOrderParameters,
    ModifyOrderParameters,
    TriggerOrderParameters,
    TwapOrderParameters,
)
from sdk.reya_ws_exec import ReyaWsExecClient
from tests.offline_clock import OFFLINE_CLOCK_S

pytestmark = pytest.mark.offline

PRIVATE_KEY = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
SIGNER = "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"
PERP_SYMBOL = "ETHRUSDPERP"
SPOT_SYMBOL = "WETHRUSD"

STOP_LOSS = AttachedTriggerParameters(
    trigger_type=OrderType.STOP_LOSS, trigger_px="1900", limit_px="1850", time_in_force=TimeInForce.IOC
)
TAKE_PROFIT = AttachedTriggerParameters(
    trigger_type=OrderType.TAKE_PROFIT,
    trigger_px="2200",
    limit_px="2190",
    time_in_force=TimeInForce.GTT,
    expires_after=OFFLINE_CLOCK_S + 3_600,
)


@pytest.fixture
def client() -> ReyaTradingClient:
    config = TradingConfig(
        api_url="https://invalid.example",  # never called: building is pure
        chain_id=89346162,
        owner_wallet_address=SIGNER,
        private_key=PRIVATE_KEY,
        account_id=12345,
        dex_id_override=2,
    )
    c = ReyaTradingClient(config)
    c._symbol_to_market_id = {PERP_SYMBOL: 1, SPOT_SYMBOL: 10_000_000_001}
    c._initialized = True
    return c


def _entry(**overrides: Any) -> LimitOrderParameters:
    fields: dict[str, Any] = {
        "symbol": PERP_SYMBOL,
        "is_buy": True,
        "limit_px": "2000",
        "qty": "0.5",
        "time_in_force": TimeInForce.GTC,
    }
    return LimitOrderParameters(**{**fields, **overrides})


def _stop(**overrides: Any) -> TriggerOrderParameters:
    fields: dict[str, Any] = {
        "symbol": PERP_SYMBOL,
        "is_buy": False,
        "trigger_px": "1900",
        "trigger_type": OrderType.STOP_LOSS,
        "limit_px": "1850",
        "time_in_force": TimeInForce.IOC,
    }
    return TriggerOrderParameters(**{**fields, **overrides})


def _twap(**overrides: Any) -> TwapOrderParameters:
    fields: dict[str, Any] = {
        "symbol": PERP_SYMBOL,
        "is_buy": True,
        "qty": "10",
        "limit_px": "2100",
        "duration_secs": 7_200,
        "interval_secs": 60,
        "reduce_only": False,
    }
    return TwapOrderParameters(**{**fields, **overrides})


def _e18(value: str) -> int:
    return int(Decimal(value) * 10**18)


def _signed_by(client: ReyaTradingClient, order: dict, quantity: int, deadline: int) -> str:
    """Who signed `order`, if `quantity` is what it signed."""
    order_types = {"LIMIT": 0, "STOP_LOSS": 1, "TAKE_PROFIT": 2, "TWAP": 3}
    times_in_force = {"GTC": 0, "IOC": 1, "GTT": 2}
    message = encode_typed_data(
        full_message={
            "types": {
                "EIP712Domain": [
                    {"name": "name", "type": "string"},
                    {"name": "version", "type": "string"},
                    {"name": "verifyingContract", "type": "address"},
                ],
                "Order": [
                    {"name": "verifyingChainId", "type": "uint256"},
                    {"name": "deadline", "type": "uint256"},
                    {"name": "order", "type": "OrderDetails"},
                ],
                "OrderDetails": _ORDER_DETAILS_TYPE,
            },
            "primaryType": "Order",
            "domain": client.signature_generator._domain,
            "message": {
                "verifyingChainId": client.config.chain_id,
                "deadline": deadline,
                "order": {
                    "accountId": 12345,
                    "marketId": 1,
                    "exchangeId": 2,
                    "orderType": order_types[order["orderType"]],
                    "quantity": quantity,
                    "limitPrice": _e18(order["limitPx"]),
                    "triggerPrice": _e18(order.get("triggerPx", "0")),
                    "timeInForce": times_in_force[order["timeInForce"]],
                    "clientOrderId": 0,
                    "reduceOnly": order.get("reduceOnly", False),
                    "postOnly": False,
                    "expiresAfter": order.get("expiresAfter", 0),
                    "signer": SIGNER,
                    "nonce": int(order["nonce"]),
                },
            },
        }
    )
    signer: str = Account.recover_message(message, signature=order["signature"])
    return signer


# ── Stops with a size ────────────────────────────────────────────────────────


@pytest.mark.parametrize("is_buy", [True, False])
def test_a_stop_with_a_qty_signs_and_sends_it(client: ReyaTradingClient, is_buy: bool) -> None:
    payload, _ = client.build_create_trigger_order_payload(_stop(is_buy=is_buy, qty="0.5"))

    assert payload["qty"] == "0.5"
    quantity = _e18("0.5") if is_buy else -_e18("0.5")
    assert _signed_by(client, payload, quantity, payload["deadline"]) == SIGNER


def test_a_stop_without_a_qty_still_protects_the_whole_position(client: ReyaTradingClient) -> None:
    payload, _ = client.build_create_trigger_order_payload(_stop())

    assert "qty" not in payload
    assert _signed_by(client, payload, -FULL_POSITION_STOP_SENTINEL, payload["deadline"]) == SIGNER


@pytest.mark.parametrize("qty", ["0", "-1"])
def test_a_stop_refuses_a_qty_that_is_not_positive(client: ReyaTradingClient, qty: str) -> None:
    """0 would sign the whole position, which is not what was asked for."""
    with pytest.raises(ValueError, match="qty must be positive"):
        client.build_create_trigger_order_payload(_stop(qty=qty))


# ── Stops placed together with an order ──────────────────────────────────────


@pytest.mark.parametrize("is_buy", [True, False])
def test_the_stops_of_an_entry_close_what_it_opens(client: ReyaTradingClient, is_buy: bool) -> None:
    payload, nonce = client.build_create_limit_order_payload(
        _entry(is_buy=is_buy, attached_triggers=[STOP_LOSS, TAKE_PROFIT])
    )

    entry_quantity = _e18("0.5") if is_buy else -_e18("0.5")
    assert _signed_by(client, payload, entry_quantity, payload["deadline"]) == SIGNER
    stop_loss, take_profit = payload["attachedTriggers"]
    assert {**stop_loss, "nonce": None, "signature": None} == {
        "orderType": "STOP_LOSS",
        "triggerPx": "1900",
        "limitPx": "1850",
        "timeInForce": "IOC",
        "nonce": None,
        "signature": None,
    }
    assert take_profit["orderType"] == "TAKE_PROFIT"
    assert take_profit["expiresAfter"] == OFFLINE_CLOCK_S + 3_600
    for stop in (stop_loss, take_profit):
        assert _signed_by(client, stop, -entry_quantity, payload["deadline"]) == SIGNER
    assert nonce < int(stop_loss["nonce"]) < int(take_profit["nonce"])


def test_the_two_stops_of_a_pair_close_the_same_side(client: ReyaTradingClient) -> None:
    payload, nonce = client.build_create_trigger_order_payload(_stop(qty="0.5", attached_triggers=[TAKE_PROFIT]))

    (take_profit,) = payload["attachedTriggers"]
    assert _signed_by(client, payload, -_e18("0.5"), payload["deadline"]) == SIGNER
    assert _signed_by(client, take_profit, -_e18("0.5"), payload["deadline"]) == SIGNER
    assert nonce < int(take_profit["nonce"])


def test_a_whole_position_pair_signs_the_sentinel_twice(client: ReyaTradingClient) -> None:
    payload, _ = client.build_create_trigger_order_payload(_stop(attached_triggers=[TAKE_PROFIT]))

    for stop in (payload, *payload["attachedTriggers"]):
        assert _signed_by(client, stop, -FULL_POSITION_STOP_SENTINEL, payload["deadline"]) == SIGNER


# ── Orders that wait for a price ─────────────────────────────────────────────


def test_a_waiting_order_signs_its_trigger_price_and_sends_its_direction(client: ReyaTradingClient) -> None:
    payload, _ = client.build_create_limit_order_payload(
        _entry(trigger_px="1990", trigger_direction=TriggerDirection.ABOVE)
    )

    assert payload["triggerPx"] == "1990"
    assert payload["triggerDirection"] == "ABOVE"
    assert _signed_by(client, payload, _e18("0.5"), payload["deadline"]) == SIGNER


def test_an_order_without_a_trigger_sends_none_of_the_new_fields(client: ReyaTradingClient) -> None:
    payload, _ = client.build_create_limit_order_payload(_entry())

    assert not {"triggerPx", "triggerDirection", "attachedTriggers"} & set(payload)


# ── TWAPs ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("is_buy", [True, False])
@pytest.mark.parametrize("reduce_only", [True, False])
def test_a_twap_signs_its_total_its_worst_price_and_the_whole_run(
    client: ReyaTradingClient, is_buy: bool, reduce_only: bool
) -> None:
    payload, _ = client.build_create_twap_order_payload(_twap(is_buy=is_buy, reduce_only=reduce_only))

    assert (payload["orderType"], payload["timeInForce"], payload["qty"]) == ("TWAP", "GTT", "10")
    assert payload["reduceOnly"] is reduce_only
    # Without one, the expiry covers the run and its settlement, with time to spare.
    assert payload["expiresAfter"] > OFFLINE_CLOCK_S + 7_200 + 60
    assert not {"triggerPx", "postOnly", "attachedTriggers"} & set(payload)
    assert _signed_by(client, payload, _e18("10") if is_buy else -_e18("10"), payload["deadline"]) == SIGNER


def test_a_twap_sends_the_schedule_that_was_asked_for(client: ReyaTradingClient) -> None:
    payload, _ = client.build_create_twap_order_payload(_twap(slippage_bps=120, randomize=True))

    assert payload["twap"] == {"durationSecs": 7_200, "intervalSecs": 60, "slippageBps": 120, "randomize": True}


def test_a_twap_that_does_not_say_gets_the_defaults_of_the_api(client: ReyaTradingClient) -> None:
    payload, _ = client.build_create_twap_order_payload(_twap())

    assert payload["twap"] == {"durationSecs": 7_200, "intervalSecs": 60, "slippageBps": 50, "randomize": False}


def test_a_twap_keeps_an_expiry_that_just_covers_it(client: ReyaTradingClient) -> None:
    expires_after = OFFLINE_CLOCK_S + 7_200 + 60

    payload, _ = client.build_create_twap_order_payload(_twap(expires_after=expires_after))
    assert payload["expiresAfter"] == expires_after
    with pytest.raises(ValueError, match="does not cover the whole TWAP"):
        client.build_create_twap_order_payload(_twap(expires_after=expires_after - 1))


@pytest.mark.parametrize(
    ("params", "message"),
    [
        (_twap(symbol=SPOT_SYMBOL), "perp-only"),
        (_twap(qty="0"), "qty must be positive"),
        (_twap(limit_px="0"), "positive price"),
        (_twap(reduce_only=None), "reduce_only must be a bool"),
        (_twap(duration_secs=299), "durationSecs"),
        (_twap(duration_secs=86_460), "durationSecs"),
        (_twap(interval_secs=29), "intervalSecs"),
        (_twap(interval_secs=0), "intervalSecs"),
        (_twap(interval_secs=70), "whole multiple"),
        (_twap(duration_secs=3_600, interval_secs=3_600), "at least 2 slices"),
        (_twap(slippage_bps=301), "slippageBps"),
        (_twap(slippage_bps=0), "slippageBps"),
        (_twap(deadline=0), "deadline"),
    ],
)
def test_a_bad_twap_uses_no_nonce(
    client: ReyaTradingClient, params: TwapOrderParameters, message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(client, "_get_next_nonce", lambda: pytest.fail("used a nonce"))

    with pytest.raises(ValueError, match=message):
        client.build_create_twap_order_payload(params)


def test_a_running_twap_reads_back_with_its_schedule_and_its_progress() -> None:
    schedule = {"durationSecs": 7_200, "intervalSecs": 60, "slippageBps": 50, "randomize": False}
    order = Order.from_dict(
        {
            "exchangeId": 1,
            "symbol": PERP_SYMBOL,
            "accountId": 12345,
            "orderId": "7",
            "qty": "10",
            "execQty": "0.1",
            "cumQty": "4.2",
            "avgFillPx": "2050.5",
            "side": "B",
            "limitPx": "2100",
            "orderType": "TWAP",
            "twap": schedule,
            "triggered": False,
            "timeInForce": "GTT",
            "expiresAfter": OFFLINE_CLOCK_S + 9_000,
            "status": "OPEN",
            "createdAt": OFFLINE_CLOCK_S * 1000,
            "lastUpdateAt": OFFLINE_CLOCK_S * 1000,
        }
    )

    assert order is not None and order.twap is not None
    assert (order.order_type, order.cum_qty, order.avg_fill_px) == (OrderType.TWAP, "4.2", "2050.5")
    assert order.twap.to_dict() == schedule


# ── Modifies ─────────────────────────────────────────────────────────────────


def _modify(client: ReyaTradingClient, **overrides: Any) -> dict:
    fields: dict[str, Any] = {
        "symbol": PERP_SYMBOL,
        "is_buy": False,
        "limit_px": "1850",
        "qty": "0.75",
        "post_only": None,
        "expires_after": None,
        "time_in_force": TimeInForce.IOC,
        "order_id": 7,
        "trigger_px": "1890",
        "order_type": OrderType.STOP_LOSS,
    }
    payload, _ = client.build_modify_order_payload(ModifyOrderParameters(**{**fields, **overrides}))
    return payload


def test_a_modify_of_a_sized_stop_signs_its_size(client: ReyaTradingClient) -> None:
    payload = _modify(client)

    assert payload["qty"] == "0.75"
    assert _signed_by(client, payload, -_e18("0.75"), payload["deadline"]) == SIGNER
    assert TriggerModifyOrderRequest(**payload).qty == "0.75"


def test_a_modify_of_a_waiting_order_signs_its_trigger_price(client: ReyaTradingClient) -> None:
    payload = _modify(client, order_type=OrderType.LIMIT, post_only=False)

    assert payload["triggerPx"] == "1890"
    assert _signed_by(client, payload, -_e18("0.75"), payload["deadline"]) == SIGNER
    assert LimitModifyOrderRequest(**payload).trigger_px == "1890"


def test_a_modify_of_a_twap_is_refused_before_a_nonce_is_used(
    client: ReyaTradingClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(client, "_get_next_nonce", lambda: pytest.fail("used a nonce"))

    with pytest.raises(ValueError, match="cancel it and place a new one"):
        _modify(
            client,
            order_type=OrderType.TWAP,
            time_in_force=TimeInForce.GTT,
            expires_after=OFFLINE_CLOCK_S + 9_000,
            post_only=False,
            trigger_px=None,
        )


# ── The wire, and what is refused before a nonce is used ─────────────────────


@pytest.mark.parametrize(
    "params",
    [
        _entry(attached_triggers=[STOP_LOSS, TAKE_PROFIT]),
        _entry(trigger_px="1990", trigger_direction=TriggerDirection.BELOW),
        _stop(qty="0.5", attached_triggers=[TAKE_PROFIT]),
        _twap(slippage_bps=120, randomize=True, client_order_id=7),
    ],
)
def test_both_transports_send_every_field(
    client: ReyaTradingClient, params: LimitOrderParameters | TriggerOrderParameters | TwapOrderParameters
) -> None:
    if isinstance(params, LimitOrderParameters):
        payload, _ = client.build_create_limit_order_payload(params)
    elif isinstance(params, TwapOrderParameters):
        payload, _ = client.build_create_twap_order_payload(params)
    else:
        payload, _ = client.build_create_trigger_order_payload(params)

    assert CreateOrderRequest(**payload).to_dict() == payload
    # The generated model writes into what it is given.
    over_ws = WsExecCreateOrderRequest.model_validate(deepcopy(payload))
    assert over_ws.model_dump(by_alias=True, exclude_none=True, mode="json") == payload


@pytest.mark.parametrize(
    ("params", "message"),
    [
        (_entry(trigger_px="1990"), "trigger_px and trigger_direction together"),
        (_entry(trigger_direction=TriggerDirection.ABOVE), "trigger_px and trigger_direction together"),
        (
            _entry(symbol=SPOT_SYMBOL, trigger_px="1990", trigger_direction=TriggerDirection.ABOVE),
            "perp-only",
        ),
        (_entry(symbol=SPOT_SYMBOL, attached_triggers=[STOP_LOSS]), "perp-only"),
        (
            _entry(
                attached_triggers=[
                    AttachedTriggerParameters(
                        trigger_type=OrderType.LIMIT,
                        trigger_px="1900",
                        limit_px="1850",
                        time_in_force=TimeInForce.IOC,
                    )
                ]
            ),
            "Unsupported trigger_type",
        ),
        (
            _entry(
                attached_triggers=[
                    STOP_LOSS,
                    AttachedTriggerParameters(
                        trigger_type=OrderType.TAKE_PROFIT,
                        trigger_px="2200",
                        limit_px="2190",
                        time_in_force=TimeInForce.GTT,
                    ),
                ]
            ),
            "GTT trigger orders require",
        ),
    ],
)
def test_a_bad_request_uses_no_nonce(
    client: ReyaTradingClient, params: LimitOrderParameters, message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(client, "_get_next_nonce", lambda: pytest.fail("used a nonce"))

    with pytest.raises(ValueError, match=message):
        client.build_create_limit_order_payload(params)


# ── An accepted order whose answer does not name its stops ────────────────────

# A server from before attached stops ignores them.

Place = Callable[..., Awaitable[Any]]


@pytest.fixture(params=["rest", "ws"])
def place(request: pytest.FixtureRequest, client: ReyaTradingClient) -> Place:
    """Places an order on one of the transports, answered with the given body.

    `meanwhile` runs between the request and its answer.
    """
    ws = ReyaWsExecClient(rest_client=client, ws_url="ws://localhost")

    async def run(
        params: LimitOrderParameters | TriggerOrderParameters,
        answer: dict[str, Any],
        meanwhile: Callable[[], Any] = lambda: None,
    ) -> Any:
        async def answered(*_args: Any, **_kwargs: Any) -> Any:
            meanwhile()
            return CreateOrderResponse.from_dict(answer) if request.param == "rest" else dict(answer)

        sender = client if request.param == "rest" else ws
        create = sender.create_limit_order if isinstance(params, LimitOrderParameters) else sender.create_trigger_order
        with patch.object(ws, "_send_and_await", answered), patch.object(client.orders, "create_order", answered):
            return await create(params)  # type: ignore[arg-type]

    return run


def _answer(*stops: tuple[OrderType, str]) -> dict[str, Any]:
    placed = [{"orderType": kind.value, "orderId": order_id, "status": "OPEN"} for kind, order_id in stops]
    return {"status": "OPEN", "orderId": "1", "limitPx": "2000", "attachedTriggers": placed}


@pytest.mark.parametrize(
    "answer",
    [
        {"status": "OPEN", "orderId": "1", "limitPx": "2000"},
        _answer(),
        _answer((OrderType.STOP_LOSS, "2")),
        _answer((OrderType.STOP_LOSS, "2"), (OrderType.STOP_LOSS, "3")),
        _answer((OrderType.STOP_LOSS, "2"), (OrderType.TAKE_PROFIT, "")),
        _answer((OrderType.STOP_LOSS, "2"), (OrderType.TAKE_PROFIT, "2")),
        _answer((OrderType.STOP_LOSS, "1"), (OrderType.TAKE_PROFIT, "2")),
    ],
    ids=["old server", "none", "one missing", "wrong type", "no id", "one id twice", "the entry's id"],
)
async def test_an_entry_whose_stops_are_not_confirmed_raises_with_the_answer(
    place: Place, answer: dict[str, Any]
) -> None:
    with pytest.raises(StopsUnconfirmedError) as raised:
        await place(_entry(attached_triggers=[STOP_LOSS, TAKE_PROFIT]), answer)

    assert str(raised.value) == "Entry accepted, stops unconfirmed. Reconcile before retrying."
    assert raised.value.response.order_id == "1"


async def test_the_answer_is_judged_by_the_stops_that_were_sent(place: Place) -> None:
    stops = [STOP_LOSS, TAKE_PROFIT]

    with pytest.raises(StopsUnconfirmedError):
        await place(_entry(attached_triggers=stops), _answer((OrderType.STOP_LOSS, "2")), stops.pop)


async def test_a_type_given_as_a_string_is_confirmed_like_any_other(place: Place) -> None:
    stop = replace(STOP_LOSS, trigger_type="STOP_LOSS")  # type: ignore[arg-type]

    assert (await place(_entry(attached_triggers=[stop]), _answer((OrderType.STOP_LOSS, "2")))).order_id == "1"


async def test_a_stop_whose_pair_is_not_confirmed_raises_with_the_answer(place: Place) -> None:
    with pytest.raises(StopsUnconfirmedError, match="Stop accepted, its pair unconfirmed") as raised:
        await place(_stop(attached_triggers=[TAKE_PROFIT]), {"status": "OPEN", "orderId": "1", "limitPx": "1850"})

    assert raised.value.response.order_id == "1"


@pytest.mark.parametrize(
    ("params", "answer"),
    [
        (
            _entry(attached_triggers=[STOP_LOSS, TAKE_PROFIT]),
            _answer((OrderType.TAKE_PROFIT, "3"), (OrderType.STOP_LOSS, "2")),
        ),
        (_stop(attached_triggers=[TAKE_PROFIT]), _answer((OrderType.TAKE_PROFIT, "2"))),
        (_entry(), {"status": "OPEN", "orderId": "1", "limitPx": "2000"}),
        (_stop(), {"status": "OPEN", "orderId": "1", "limitPx": "1850"}),
    ],
    ids=["entry with stops", "pair", "plain order", "plain stop"],
)
async def test_a_confirmed_or_plain_order_returns_its_answer(
    place: Place, params: LimitOrderParameters | TriggerOrderParameters, answer: dict[str, Any]
) -> None:
    assert (await place(params, answer)).order_id == "1"
