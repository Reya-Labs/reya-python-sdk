# pylint: disable=protected-access,redefined-outer-name
"""RPI (Retail Price Improvement) orders: client guards and wire shape.

Offline (no devnet): builds create and modify payloads with a fixed key and a
hand-seeded symbol→marketId map, and asserts on

- the client-side shape guards that mirror the venue's INVALID_RPI_ERROR rule:
  an RPI order is a post-only GTC/GTT LIMIT that is not reduce-only, never a
  TP/SL (which may still restate ``rpi=False``), never on a spot market, and
  ``rpi`` must be a real ``bool``. Every refusal happens before a
  nonce is claimed.
- the wire: ``rpi: true`` is sent when requested and the field is absent when
  ``rpi`` is False or unset, so a non-RPI order's payload is unchanged.
- modify: ``rpi`` is restated (sent as ``true`` for a resting RPI order) and
  omitted otherwise.
- the generated REST and ws-exec request models carry ``rpi`` through to JSON.

The signature parity (``rpi`` is not signed) lives in
tests/parity/test_rpi_signature_parity.py.
"""

from __future__ import annotations

from typing import Any

import pytest

from sdk.async_exec_api.create_order_request import CreateOrderRequest as WsCreateOrderRequest
from sdk.async_exec_api.limit_modify_order_request import LimitModifyOrderRequest as WsLimitModifyOrderRequest
from sdk.open_api.models.create_order_request import CreateOrderRequest
from sdk.open_api.models.limit_modify_order_request import LimitModifyOrderRequest
from sdk.open_api.models.modify_order_request import ModifyOrderRequest
from sdk.open_api.models.order_type import OrderType
from sdk.open_api.models.time_in_force import TimeInForce
from sdk.reya_rest_api import ReyaTradingClient
from sdk.reya_rest_api.config import TradingConfig
from sdk.reya_rest_api.models.orders import LimitOrderParameters, ModifyOrderParameters
from tests.offline_clock import OFFLINE_CLOCK_S

pytestmark = pytest.mark.offline

PRIVATE_KEY = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
SIGNER_ADDRESS = "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"
CHAIN_ID = 89346162
PERP_SYMBOL = "ETHRUSDPERP"
SPOT_SYMBOL = "WETHRUSD"
GTT_EXPIRES_AFTER = OFFLINE_CLOCK_S + 3600


@pytest.fixture
def client() -> ReyaTradingClient:
    config = TradingConfig(
        api_url="https://invalid.example",  # never called — building is pure
        chain_id=CHAIN_ID,
        owner_wallet_address=SIGNER_ADDRESS,
        private_key=PRIVATE_KEY,
        account_id=12345,
        dex_id_override=2,
    )
    c = ReyaTradingClient(config)
    c._symbol_to_market_id = {PERP_SYMBOL: 1, SPOT_SYMBOL: 10_000_000_001}
    c._initialized = True
    return c


def _nonce_watermark(client: ReyaTradingClient) -> int:
    return ReyaTradingClient._wallet_nonces.get(client.owner_wallet_address.lower(), 0)


def _create(**overrides: Any) -> LimitOrderParameters:
    fields: dict[str, Any] = {
        "symbol": PERP_SYMBOL,
        "is_buy": True,
        "limit_px": "2000",
        "qty": "0.5",
        "time_in_force": TimeInForce.GTC,
        "post_only": True,
        "rpi": True,
    }
    fields.update(overrides)
    return LimitOrderParameters(**fields)


def _modify(**overrides: Any) -> ModifyOrderParameters:
    fields: dict[str, Any] = {
        "symbol": PERP_SYMBOL,
        "is_buy": True,
        "limit_px": "2001",
        "qty": "0.5",
        "post_only": True,
        "expires_after": None,
        "time_in_force": TimeInForce.GTC,
        "order_id": 42,
        "rpi": True,
    }
    fields.update(overrides)
    return ModifyOrderParameters(**fields)


# --- create: wire shape ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "tif,expires_after",
    [(TimeInForce.GTC, None), (TimeInForce.GTT, GTT_EXPIRES_AFTER)],
)
def test_rpi_create_sends_rpi_true(client: ReyaTradingClient, tif: TimeInForce, expires_after: Any) -> None:
    payload, _ = client.build_create_limit_order_payload(_create(time_in_force=tif, expires_after=expires_after))
    assert payload["rpi"] is True
    assert payload["postOnly"] is True
    assert payload["orderType"] == "LIMIT"
    assert payload["timeInForce"] == tif.value
    assert "reduceOnly" not in payload
    # The SDK never sends postOnlyMode, so the venue applies REJECT, the only
    # mode an RPI order accepts.
    assert "postOnlyMode" not in payload


@pytest.mark.parametrize("rpi", [False, None])
def test_non_rpi_create_omits_the_field(client: ReyaTradingClient, rpi: Any) -> None:
    payload, _ = client.build_create_limit_order_payload(_create(rpi=rpi))
    assert "rpi" not in payload


def test_create_rpi_default_is_unset() -> None:
    params = LimitOrderParameters(symbol=PERP_SYMBOL, is_buy=True, limit_px="1", qty="1", time_in_force=TimeInForce.GTC)
    assert params.rpi is None


# --- create: guards (all before the nonce) --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "overrides,match",
    [
        ({"post_only": None}, "rpi orders must be post-only"),
        ({"post_only": False}, "rpi orders must be post-only"),
        ({"time_in_force": TimeInForce.IOC, "post_only": False}, "rpi orders must be GTC or GTT"),
        ({"time_in_force": TimeInForce.IOC}, "rpi orders must be GTC or GTT"),
        ({"reduce_only": True}, "rpi orders cannot be reduce-only"),
        ({"rpi": "true"}, "rpi must be a bool"),
        ({"rpi": 1}, "rpi must be a bool"),
    ],
)
def test_rpi_create_guards(client: ReyaTradingClient, overrides: dict[str, Any], match: str) -> None:
    before = _nonce_watermark(client)
    with pytest.raises(ValueError, match=match):
        client.build_create_limit_order_payload(_create(**overrides))
    assert _nonce_watermark(client) == before, "a refused RPI order must not claim a nonce"


def test_rpi_guard_does_not_affect_non_rpi_reduce_only_ioc(client: ReyaTradingClient) -> None:
    """A plain reduce-only IOC (no rpi) keeps working exactly as before."""
    payload, _ = client.build_create_limit_order_payload(
        _create(rpi=None, post_only=None, time_in_force=TimeInForce.IOC, reduce_only=True)
    )
    assert payload["reduceOnly"] is True
    assert "rpi" not in payload


# --- modify ---------------------------------------------------------------------------------------------------------


def test_rpi_modify_restates_rpi(client: ReyaTradingClient) -> None:
    payload, _ = client.build_modify_order_payload(_modify())
    assert payload["rpi"] is True
    assert payload["postOnly"] is True


def test_rpi_modify_gtt(client: ReyaTradingClient) -> None:
    payload, _ = client.build_modify_order_payload(
        _modify(time_in_force=TimeInForce.GTT, expires_after=GTT_EXPIRES_AFTER)
    )
    assert payload["rpi"] is True
    assert payload["timeInForce"] == "GTT"


@pytest.mark.parametrize("rpi", [False, None])
def test_non_rpi_modify_omits_the_field(client: ReyaTradingClient, rpi: Any) -> None:
    payload, _ = client.build_modify_order_payload(_modify(rpi=rpi))
    assert "rpi" not in payload


@pytest.mark.parametrize(
    "overrides,match",
    [
        ({"post_only": False}, "rpi orders must be post-only"),
        ({"time_in_force": TimeInForce.IOC}, "rpi orders must be GTC or GTT"),
        ({"reduce_only": True}, "rpi orders cannot be reduce-only"),
        ({"rpi": "yes"}, "rpi must be a bool"),
    ],
)
def test_rpi_modify_guards(client: ReyaTradingClient, overrides: dict[str, Any], match: str) -> None:
    before = _nonce_watermark(client)
    with pytest.raises(ValueError, match=match):
        client.build_modify_order_payload(_modify(**overrides))
    assert _nonce_watermark(client) == before


def _trigger_modify(order_type: OrderType, rpi: Any) -> ModifyOrderParameters:
    return _modify(
        order_type=order_type,
        qty=None,
        post_only=None,
        trigger_px="1900",
        limit_px="1890",
        rpi=rpi,
    )


@pytest.mark.parametrize("order_type", [OrderType.STOP_LOSS, OrderType.TAKE_PROFIT])
def test_trigger_modify_refuses_rpi_true(client: ReyaTradingClient, order_type: OrderType) -> None:
    """TP/SL orders are never RPI (the API answers INVALID_RPI_ERROR)."""
    before = _nonce_watermark(client)
    with pytest.raises(ValueError, match="rpi is not supported on TP/SL trigger orders"):
        client.build_modify_order_payload(_trigger_modify(order_type, True))
    assert _nonce_watermark(client) == before


@pytest.mark.parametrize("rpi", [False, None])
@pytest.mark.parametrize("order_type", [OrderType.STOP_LOSS, OrderType.TAKE_PROFIT])
def test_trigger_modify_accepts_omitted_or_false_rpi(
    client: ReyaTradingClient, order_type: OrderType, rpi: Any
) -> None:
    """The API lets a trigger omit ``rpi`` or send false; neither goes on the wire."""
    payload, _ = client.build_modify_order_payload(_trigger_modify(order_type, rpi))
    assert "rpi" not in payload


def test_trigger_modify_refuses_non_bool_rpi(client: ReyaTradingClient) -> None:
    with pytest.raises(ValueError, match="rpi must be a bool"):
        client.build_modify_order_payload(_trigger_modify(OrderType.STOP_LOSS, "false"))


def test_rpi_is_perp_only(client: ReyaTradingClient) -> None:
    """Spot markets carry no RPI book (the API answers RPI_MARKET_DISABLED_ERROR)."""
    before = _nonce_watermark(client)
    with pytest.raises(ValueError, match="rpi orders are only supported on perp markets"):
        client.build_create_limit_order_payload(_create(symbol=SPOT_SYMBOL))
    with pytest.raises(ValueError, match="rpi orders are only supported on perp markets"):
        client.build_modify_order_payload(_modify(symbol=SPOT_SYMBOL))
    assert _nonce_watermark(client) == before


# --- generated request models carry rpi -----------------------------------------------------------------------------


def test_rest_create_request_model_round_trips_rpi(client: ReyaTradingClient) -> None:
    payload, _ = client.build_create_limit_order_payload(_create())
    body = CreateOrderRequest(**payload).to_dict()
    assert body["rpi"] is True

    plain, _ = client.build_create_limit_order_payload(_create(rpi=None))
    assert "rpi" not in CreateOrderRequest(**plain).to_dict()


def test_rest_modify_request_model_round_trips_rpi(client: ReyaTradingClient) -> None:
    payload, _ = client.build_modify_order_payload(_modify())
    body = ModifyOrderRequest(LimitModifyOrderRequest(**payload)).to_dict()
    assert isinstance(body, dict)
    assert body["rpi"] is True


def test_ws_exec_request_models_round_trip_rpi(client: ReyaTradingClient) -> None:
    payload, _ = client.build_create_limit_order_payload(_create())
    dumped = WsCreateOrderRequest.model_validate(payload).model_dump(by_alias=True, exclude_none=True)
    assert dumped["rpi"] is True

    modify_payload, _ = client.build_modify_order_payload(_modify())
    dumped = WsLimitModifyOrderRequest.model_validate(modify_payload).model_dump(by_alias=True, exclude_none=True)
    assert dumped["rpi"] is True
