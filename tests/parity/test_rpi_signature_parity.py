# pylint: disable=protected-access,redefined-outer-name
"""``rpi`` is request intent, never part of the EIP-712 ``OrderDetails``.

An RPI fill settles on chain as an ordinary post-only maker fill, so the venue
verifies an RPI order's signature over exactly the same 14-field struct as any
other order. These tests pin that through the real client builders:

- an RPI create and an RPI modify sign the SAME bytes as the TS-generated golden
  vectors for the identical non-RPI order (``order_gtt_post_only`` and
  ``order_modify_state`` in test_signature_parity.py), so the digest is
  unchanged by ``rpi``;
- the payloads with and without ``rpi`` differ in the ``rpi`` key only;
- neither ``sign_order`` nor the signed ``Order`` / ``OrderDetails`` types know
  about ``rpi``.
"""

from __future__ import annotations

from typing import Any

import inspect

import pytest

from sdk.open_api.models.time_in_force import TimeInForce
from sdk.reya_rest_api import ReyaTradingClient
from sdk.reya_rest_api.auth import signatures
from sdk.reya_rest_api.auth.signatures import SignatureGenerator
from sdk.reya_rest_api.config import TradingConfig
from sdk.reya_rest_api.models.orders import LimitOrderParameters, ModifyOrderParameters
from tests.parity.test_signature_parity import EXPECTED_SIGNATURES

pytestmark = pytest.mark.offline

PRIVATE_KEY = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
SIGNER_ADDRESS = "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"
CHAIN_ID = 89346162
GOLDEN_NONCE = 1700000000000000


@pytest.fixture
def offline_client(monkeypatch: pytest.MonkeyPatch) -> ReyaTradingClient:
    config = TradingConfig(
        api_url="https://invalid.example",  # never called — building is pure
        chain_id=CHAIN_ID,
        owner_wallet_address=SIGNER_ADDRESS,
        private_key=PRIVATE_KEY,
        account_id=12345,
        dex_id_override=2,
    )
    client = ReyaTradingClient(config)
    client._symbol_to_market_id = {"ETHRUSDPERP": 1}
    client._initialized = True
    # The create builder draws its nonce from the per-wallet counter; pin it to
    # the golden vector's nonce so both builds sign the same struct.
    monkeypatch.setattr(client, "_get_next_nonce", lambda: GOLDEN_NONCE)
    return client


def _gtt_post_only_create(rpi: Any) -> LimitOrderParameters:
    """The ``order_gtt_post_only`` golden vector's order, as client parameters."""
    return LimitOrderParameters(
        symbol="ETHRUSDPERP",
        is_buy=True,
        limit_px="3000",
        qty="0.5",
        time_in_force=TimeInForce.GTT,
        post_only=True,
        client_order_id=42,
        expires_after=1745000600,
        deadline=1745000000,
        rpi=rpi,
    )


def _modify_state(rpi: Any) -> ModifyOrderParameters:
    """The ``order_modify_state`` golden vector's modify, as client parameters."""
    return ModifyOrderParameters(
        symbol="ETHRUSDPERP",
        is_buy=True,
        limit_px="2950",
        qty="0.75",
        post_only=True,
        expires_after=1745003600,
        time_in_force=TimeInForce.GTT,
        order_id=63552420354981888,
        client_order_id=42,
        nonce=1700000000000005,
        deadline=1745000300,
        rpi=rpi,
    )


@pytest.mark.parametrize("rpi", [True, False, None])
def test_rpi_create_signs_the_ts_golden_vector(offline_client: ReyaTradingClient, rpi: Any) -> None:
    payload, nonce = offline_client.build_create_limit_order_payload(_gtt_post_only_create(rpi))
    assert nonce == GOLDEN_NONCE
    assert payload["signature"] == EXPECTED_SIGNATURES["order_gtt_post_only"], (
        f"rpi={rpi!r} changed the create signature:\n  py:  {payload['signature']}\n"
        f"  ts:  {EXPECTED_SIGNATURES['order_gtt_post_only']}"
    )


@pytest.mark.parametrize("rpi", [True, False, None])
def test_rpi_modify_signs_the_ts_golden_vector(offline_client: ReyaTradingClient, rpi: Any) -> None:
    payload, _ = offline_client.build_modify_order_payload(_modify_state(rpi))
    assert payload["signature"] == EXPECTED_SIGNATURES["order_modify_state"], (
        f"rpi={rpi!r} changed the modify signature:\n  py:  {payload['signature']}\n"
        f"  ts:  {EXPECTED_SIGNATURES['order_modify_state']}"
    )


def test_rpi_payload_differs_only_in_the_rpi_key(offline_client: ReyaTradingClient) -> None:
    with_rpi, _ = offline_client.build_create_limit_order_payload(_gtt_post_only_create(True))
    without_rpi, _ = offline_client.build_create_limit_order_payload(_gtt_post_only_create(None))
    assert with_rpi.pop("rpi") is True
    assert with_rpi == without_rpi

    modify_with, _ = offline_client.build_modify_order_payload(_modify_state(True))
    modify_without, _ = offline_client.build_modify_order_payload(_modify_state(None))
    assert modify_with.pop("rpi") is True
    assert modify_with == modify_without


def test_signed_order_types_have_no_rpi_field() -> None:
    assert "rpi" not in inspect.signature(SignatureGenerator.sign_order).parameters
    for name, value in vars(signatures).items():
        if isinstance(value, dict):
            for type_name, fields in value.items():
                if isinstance(fields, list) and all(isinstance(f, dict) and "name" in f for f in fields):
                    assert all(
                        f["name"].lower() != "rpi" for f in fields
                    ), f"{name}[{type_name}] signs an rpi field; rpi must stay unsigned"
        if isinstance(value, list) and all(isinstance(f, dict) and "name" in f for f in value):
            assert all(f["name"].lower() != "rpi" for f in value), f"{name} signs an rpi field"
