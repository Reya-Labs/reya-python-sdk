# pylint: disable=protected-access,redefined-outer-name
"""Custom leverage (POST /v2/updateLeverage, GET /v2/wallet/{address}/leverages).

Offline: the leverage -> customRisk conversion (the integer rule the server
verifies signatures against), the SetAccountMarketCustomRisk sign/recover round
trip, the client's guards ahead of signing, and the client methods end to end
with only the HTTP transport mocked, so the request body asserted here is the
exact JSON the API receives.
"""

from __future__ import annotations

from typing import Any

import json
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
from eth_account import Account
from eth_account.messages import encode_typed_data
from pydantic import ValidationError

from sdk.async_exec_api.request_error_code import RequestErrorCode as WsExecRequestErrorCode
from sdk.open_api.exceptions import BadRequestException
from sdk.open_api.models.market_definition import MarketDefinition
from sdk.open_api.models.position_risk import PositionRisk
from sdk.open_api.models.request_error_code import RequestErrorCode
from sdk.open_api.models.update_leverage_request import UpdateLeverageRequest
from sdk.open_api.models.update_leverage_response import UpdateLeverageResponse
from sdk.open_api.models.wallet_leverage import WalletLeverage
from sdk.reya_rest_api import ReyaTradingClient
from sdk.reya_rest_api.auth.custom_leverage import (
    MAX_CUSTOM_RISK_E18,
    RESET_CUSTOM_RISK,
    canonical_leverage,
    custom_risk_for_leverage_setting,
    custom_risk_from_leverage,
    format_leverage,
    parse_im_multiplier,
    parse_leverage,
)
from sdk.reya_rest_api.auth.signatures import (
    _SET_ACCOUNT_MARKET_CUSTOM_RISK_TYPE,
    SET_ACCOUNT_MARKET_CUSTOM_RISK_PRIMARY_TYPE,
    set_account_market_custom_risk_message,
)
from sdk.reya_rest_api.client import DEFAULT_DEADLINE_S, UPDATE_LEVERAGE_MAX_DEADLINE_S
from sdk.reya_rest_api.config import MAINNET_ORDERS_GATEWAY, TradingConfig
from tests.offline_clock import OFFLINE_CLOCK_S

pytestmark = pytest.mark.offline

E18 = 10**18
E54 = E18**3
E58 = 10**58
M_1_3 = 1_300_000_000_000_000_000

PRIVATE_KEY = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
SIGNER_ADDRESS = "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"
CHAIN_ID = 1729
API_URL = "https://api.example.test/v2"
ACCOUNT_ID = 4021
SYMBOL = "ETHRUSDPERP"
MARKET_ID = 3
MAX_LEVERAGE = 25
PINNED_DEADLINE = OFFLINE_CLOCK_S + 120
TX_HASH = "0x" + "ab" * 32

TYPES = {SET_ACCOUNT_MARKET_CUSTOM_RISK_PRIMARY_TYPE: _SET_ACCOUNT_MARKET_CUSTOM_RISK_TYPE}
DOMAIN = {"name": "Reya", "version": "1", "verifyingContract": MAINNET_ORDERS_GATEWAY}


def market_payload(**overrides: Any) -> dict[str, Any]:
    return {
        "symbol": SYMBOL,
        "marketId": MARKET_ID,
        "minOrderQty": "0.01",
        "qtyStepSize": "0.01",
        "tickSize": "0.01",
        "liquidationMarginParameter": "0.02",
        "initialMarginParameter": "0.026",
        "imMultiplier": "1.3",
        "maxLeverage": MAX_LEVERAGE,
        "oiCap": "1000",
        **overrides,
    }


def market(**overrides: Any) -> MarketDefinition:
    definition = MarketDefinition.from_dict(market_payload(**overrides))
    assert definition is not None
    return definition


def recover(custom_risk: int, deadline: int, signature: str, account_id: int = ACCOUNT_ID) -> str:
    """Recover the signer the way the API does: over the value IT computes."""
    message = set_account_market_custom_risk_message(CHAIN_ID, account_id, MARKET_ID, custom_risk, deadline)
    return str(Account.recover_message(encode_typed_data(DOMAIN, TYPES, message), signature=signature))


@pytest.fixture
def client() -> ReyaTradingClient:
    config = TradingConfig(
        api_url=API_URL,
        chain_id=CHAIN_ID,
        owner_wallet_address=SIGNER_ADDRESS,
        private_key=PRIVATE_KEY,
        account_id=ACCOUNT_ID,
    )
    return ReyaTradingClient(config)


def _last_nonce(client: ReyaTradingClient) -> int:
    return ReyaTradingClient._wallet_nonces.get(client.owner_wallet_address.lower(), 0)


# ============================================================================
# Conversion: leverage -> customRisk
# ============================================================================


@pytest.mark.parametrize(
    "leverage,max_leverage,expected",
    [
        # The examples of POST /v2/updateLeverage, shared with the API and the UI.
        ("10", 25, 5_917_159_763_313_610),
        ("5.34", 25, 20_750_605_855_439_162),
        ("25", 25, 0),
    ],
)
def test_spec_examples_at_a_1_3_multiplier(leverage: str, max_leverage: int, expected: int) -> None:
    assert custom_risk_for_leverage_setting(leverage, parse_im_multiplier("1.3"), max_leverage) == expected


@pytest.mark.parametrize(
    "leverage,expected",
    [
        (1, 591_715_976_331_360_947),
        (10, 5_917_159_763_313_610),
        (25, 946_745_562_130_178),
        (50, 236_686_390_532_545),
        ("1.01", 580_056_833_968_592_243),
        ("5.5", 19_560_858_721_697_883),
        ("5.34", 20_750_605_855_439_162),
        ("24.99", 947_503_413_260_240),
    ],
)
def test_conversion_table_for_a_1_3_multiplier(leverage: int | str, expected: int) -> None:
    assert custom_risk_from_leverage(leverage, parse_im_multiplier("1.3")) == expected


@pytest.mark.parametrize("multiplier", ["1", "1.3", "1.5", "4"])
def test_whole_leverage_signs_what_the_whole_number_formula_signed(multiplier: str) -> None:
    # Hundredths change nothing for a whole number: ceil(10^58 / (m^2 (100 L)^2))
    # is ceil(10^54 / (m^2 L^2)), the value signed before decimals were allowed.
    m = parse_im_multiplier(multiplier)
    for leverage in range(1, 101):
        whole_number_rule = -(-E54 // (m * m * leverage * leverage))
        for spelling in (leverage, str(leverage), f"{leverage}.0", f"{leverage}.00", Decimal(leverage)):
            assert custom_risk_from_leverage(spelling, m) == whole_number_rule, (multiplier, spelling)


@pytest.mark.parametrize(
    "leverage,hundredths",
    [("1.01", 101), ("5.5", 550), ("5.34", 534), ("24.99", 2499), ("99.99", 9999), ("1.1", 110)],
)
@pytest.mark.parametrize("multiplier", [M_1_3, E18, 1_500_000_000_000_000_000, 4 * E18])
def test_decimal_leverage_rounds_up_in_hundredths(leverage: str, hundredths: int, multiplier: int) -> None:
    value = custom_risk_from_leverage(leverage, multiplier)
    scale = multiplier * multiplier * hundredths * hundredths
    # value * m^2 * C^2 >= 10^58  <=>  1 / (m * sqrt(value)) <= C / 100
    assert value * scale >= E58
    assert (value - 1) * scale < E58
    assert custom_risk_from_leverage(Decimal(leverage), multiplier) == value


def test_a_hundredth_more_leverage_signs_a_smaller_value() -> None:
    assert (
        custom_risk_from_leverage("24.99", M_1_3)
        > custom_risk_from_leverage(25, M_1_3)
        > custom_risk_from_leverage("25.01", M_1_3)
    )


def test_conversion_is_exact_when_the_division_is() -> None:
    assert custom_risk_from_leverage(5, parse_im_multiplier("2")) == 10_000_000_000_000_000
    assert custom_risk_from_leverage(5, parse_im_multiplier("1.0")) == 40_000_000_000_000_000


@pytest.mark.parametrize(
    "leverage,multiplier",
    [
        (1, M_1_3),
        (7, M_1_3),
        (33, M_1_3),
        (100, M_1_3),
        (3, 1_123_456_789_012_345_678),
        (99, 1_999_999_999_999_999_999),
    ],
)
def test_conversion_rounds_up_to_the_smallest_value_not_exceeding_the_leverage(leverage: int, multiplier: int) -> None:
    value = custom_risk_from_leverage(leverage, multiplier)
    scale = multiplier * multiplier * leverage * leverage
    # value * m^2 * L^2 >= 10^54  <=>  1 / (m * sqrt(value)) <= L
    assert value * scale >= E54
    assert (value - 1) * scale < E54


def test_conversion_bounds() -> None:
    assert custom_risk_from_leverage(1, E18) == MAX_CUSTOM_RISK_E18
    # m * L < 1 needs a value above 1, which Core rejects.
    with pytest.raises(ValueError, match="outside"):
        custom_risk_from_leverage(1, E18 // 2)
    assert custom_risk_from_leverage(2, E18 // 2) == MAX_CUSTOM_RISK_E18


@pytest.mark.parametrize("leverage", [0, -1, "0", "0.00", "-1", 1.5, 10.0, True, None, "1e1", "5.345", Decimal("-2")])
def test_conversion_rejects_a_non_positive_or_malformed_leverage(leverage: Any) -> None:
    with pytest.raises(ValueError, match="leverage"):
        custom_risk_from_leverage(leverage, M_1_3)


@pytest.mark.parametrize("leverage", [MAX_LEVERAGE, "25", "25.0", "25.00", Decimal("25"), Decimal("25.000")])
def test_leverage_at_the_maximum_signs_the_reset(leverage: Any) -> None:
    assert custom_risk_for_leverage_setting(leverage, M_1_3, MAX_LEVERAGE) == RESET_CUSTOM_RISK == 0


def test_leverage_below_the_maximum_signs_the_conversion() -> None:
    assert custom_risk_for_leverage_setting(1, M_1_3, 1) == 0
    assert custom_risk_for_leverage_setting(24, M_1_3, MAX_LEVERAGE) == custom_risk_from_leverage(24, M_1_3)
    assert custom_risk_for_leverage_setting("24.99", M_1_3, MAX_LEVERAGE) == custom_risk_from_leverage("24.99", M_1_3)
    assert custom_risk_for_leverage_setting("1", M_1_3, MAX_LEVERAGE) == custom_risk_from_leverage(1, M_1_3)


@pytest.mark.parametrize(
    "leverage,match",
    [
        ("5.345", "at most two decimal places"),
        (Decimal("5.345"), "at most two decimal places"),
        ("0.99", "at least 1"),
        ("0.5", "at least 1"),
        ("0", "at least 1"),
        ("0.00", "at least 1"),
        (0, "at least 1"),
        (-1, "at least 1"),
        (Decimal("0.5"), "at least 1"),
        (Decimal("-1"), "at least 1"),
        ("05.3", "leading zeros"),
        ("010", "leading zeros"),
        ("00", "leading zeros"),
        ("25.01", "from 1 to the market's maxLeverage 25"),
        (26, "from 1 to the market's maxLeverage 25"),
        (Decimal("25.01"), "from 1 to the market's maxLeverage 25"),
        ("-1", "plain decimal string"),
        ("+5", "plain decimal string"),
        ("1e1", "plain decimal string"),
        ("1E1", "plain decimal string"),
        (" 5", "plain decimal string"),
        ("5 ", "plain decimal string"),
        ("5.", "plain decimal string"),
        (".5", "plain decimal string"),
        ("5,34", "plain decimal string"),
        ("", "plain decimal string"),
        ("\u0665", "plain decimal string"),  # ARABIC-INDIC DIGIT FIVE: \d would match it
        (5.34, "not a float"),
        (0.1 + 0.2, "not a float"),
        (25.0, "not a float"),
        (True, "not a bool"),
        (None, "int, a str or a Decimal"),
        (Decimal("NaN"), "finite"),
        (Decimal("Infinity"), "finite"),
    ],
)
def test_setting_rejects_a_leverage_naming_the_rule(leverage: Any, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        custom_risk_for_leverage_setting(leverage, M_1_3, MAX_LEVERAGE)


@pytest.mark.parametrize("max_leverage", [0, -5, 10.5, "25", True])
def test_setting_rejects_a_max_leverage_that_is_not_a_positive_whole_number(max_leverage: Any) -> None:
    with pytest.raises(ValueError, match="max_leverage"):
        custom_risk_for_leverage_setting(10, M_1_3, max_leverage)


@pytest.mark.parametrize(
    "leverage,hundredths,wire",
    [
        (10, 1000, "10"),
        ("10", 1000, "10"),
        ("10.00", 1000, "10"),
        ("1", 100, "1"),
        ("1.00", 100, "1"),
        ("5.3", 530, "5.3"),
        ("5.30", 530, "5.3"),
        ("5.34", 534, "5.34"),
        ("5.04", 504, "5.04"),
        ("1.01", 101, "1.01"),
        ("24.99", 2499, "24.99"),
        (Decimal("5.34"), 534, "5.34"),
        (Decimal("5.340"), 534, "5.34"),
        (Decimal("1E+1"), 1000, "10"),
        (Decimal("0.5E+1"), 500, "5"),
        (Decimal("5340E-3"), 534, "5.34"),
        (Decimal("1E+2"), 10000, "100"),
        # Beyond Decimal's default 28-digit context: still exact.
        ("1234567890123456789012345678901.23", 123456789012345678901234567890123, "1234567890123456789012345678901.23"),
    ],
)
def test_leverage_parses_to_hundredths_and_formats_canonically(leverage: Any, hundredths: int, wire: str) -> None:
    assert parse_leverage(leverage) == hundredths
    assert format_leverage(hundredths) == wire
    assert canonical_leverage(leverage) == wire


@pytest.mark.parametrize(
    "leverage,match",
    [
        (Decimal("1E-1000000000"), "two decimal places"),
        (Decimal("5E-3"), "two decimal places"),
        (Decimal("1E+1000000000"), "too large"),
        (Decimal("-1E+1000000000"), "too large"),
        (Decimal("0E+1000000000"), "at least 1"),
        (Decimal("0E-1000000000"), "at least 1"),
    ],
)
def test_a_decimal_with_an_extreme_exponent_is_refused_without_expanding_it(leverage: Decimal, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        parse_leverage(leverage)


@pytest.mark.parametrize("hundredths", [0, 99, -100, True, 100.0])
def test_format_refuses_what_is_not_a_leverage(hundredths: Any) -> None:
    with pytest.raises(ValueError):
        format_leverage(hundredths)


@pytest.mark.parametrize(
    "spelling",
    [
        "1", "1.0", "1.00", "1.01", "5.3", "5.34", "10", "10.5", "25", "100", "99.99", "1000000",
        "0", "0.5", "0.99", "0.00", "00", "05.3", "010", "5.345", "1.000", "1e1", "-1", "+1", " 5", "5.", ".5", "",
    ],
)  # fmt: skip
def test_string_leverage_is_accepted_exactly_when_the_spec_pattern_accepts_it(spelling: str) -> None:
    # The generated request model carries the shared `Leverage` schema's pattern,
    # ^[1-9]\d*(\.\d{1,2})?$: the SDK's parser agrees with it on every spelling.
    fields: dict[str, Any] = {
        "accountId": ACCOUNT_ID,
        "symbol": SYMBOL,
        "deadline": PINNED_DEADLINE,
        "signature": "0x" + "11" * 65,
        "signerWallet": SIGNER_ADDRESS,
    }
    try:
        UpdateLeverageRequest(**fields, leverage=spelling)
        spec_accepts = True
    except ValidationError:
        spec_accepts = False
    try:
        parse_leverage(spelling)
        sdk_accepts = True
    except ValueError:
        sdk_accepts = False
    assert sdk_accepts == spec_accepts


@pytest.mark.parametrize(
    "decimal,raw",
    [
        ("1.3", M_1_3),
        ("1", E18),
        ("1.0", E18),
        ("2", 2 * E18),
        ("1.2999999999999998", 1_299_999_999_999_999_800),
        ("0.000000000000000001", 1),
        # Beyond Decimal's default 28-digit context: still exact.
        ("123456789012.123456789012345678", 123_456_789_012_123_456_789_012_345_678),
    ],
)
def test_im_multiplier_parses_exactly(decimal: str, raw: int) -> None:
    assert parse_im_multiplier(decimal) == raw


@pytest.mark.parametrize(
    "value", ["", "-1.3", "1.3e0", "1E18", "0", "0.0", "1.0000000000000000001", " 1.3", "1,3", "NaN", 1.3, None]
)
def test_im_multiplier_rejects_anything_but_a_positive_plain_decimal(value: Any) -> None:
    with pytest.raises(ValueError, match="imMultiplier"):
        parse_im_multiplier(value)


# ============================================================================
# Signing
# ============================================================================


def test_signature_recovers_to_the_signer_over_the_signed_value(client: ReyaTradingClient) -> None:
    custom_risk = custom_risk_from_leverage(10, M_1_3)
    signature = client.signature_generator.sign_set_account_market_custom_risk(
        account_id=ACCOUNT_ID,
        market_id=MARKET_ID,
        custom_risk=custom_risk,
        deadline=PINNED_DEADLINE,
    )
    assert recover(custom_risk, PINNED_DEADLINE, signature) == SIGNER_ADDRESS
    # Any other value, e.g. a client that rounded down, recovers someone else.
    assert recover(custom_risk - 1, PINNED_DEADLINE, signature) != SIGNER_ADDRESS
    assert recover(custom_risk, PINNED_DEADLINE + 1, signature) != SIGNER_ADDRESS


@pytest.mark.parametrize("custom_risk", [-1, MAX_CUSTOM_RISK_E18 + 1])
def test_signer_refuses_a_value_core_rejects(client: ReyaTradingClient, custom_risk: int) -> None:
    with pytest.raises(ValueError, match="custom_risk"):
        client.signature_generator.sign_set_account_market_custom_risk(
            account_id=ACCOUNT_ID, market_id=MARKET_ID, custom_risk=custom_risk, deadline=PINNED_DEADLINE
        )


# ============================================================================
# Client payload builder
# ============================================================================


def test_payload_signs_the_server_computed_value(client: ReyaTradingClient) -> None:
    payload = client.build_update_leverage_payload(market(), 10, deadline=PINNED_DEADLINE)
    assert payload == {
        "accountId": ACCOUNT_ID,
        "symbol": SYMBOL,
        "leverage": "10",
        "deadline": PINNED_DEADLINE,
        "signature": payload["signature"],
        "signerWallet": SIGNER_ADDRESS,
    }
    assert recover(5_917_159_763_313_610, PINNED_DEADLINE, payload["signature"]) == SIGNER_ADDRESS


@pytest.mark.parametrize("leverage", ["5.34", Decimal("5.34"), Decimal("5.340")])
def test_payload_signs_a_decimal_leverage_and_sends_it_as_a_string(client: ReyaTradingClient, leverage: Any) -> None:
    payload = client.build_update_leverage_payload(market(), leverage, deadline=PINNED_DEADLINE)
    assert payload["leverage"] == "5.34"
    assert recover(20_750_605_855_439_162, PINNED_DEADLINE, payload["signature"]) == SIGNER_ADDRESS
    # The generated request model takes the payload as it is sent.
    assert UpdateLeverageRequest(**payload).to_dict()["leverage"] == "5.34"


@pytest.mark.parametrize(
    "leverage,wire", [("5.30", "5.3"), ("10.00", "10"), (Decimal("1E+1"), "10"), ("24.99", "24.99")]
)
def test_payload_sends_the_canonical_leverage_string(client: ReyaTradingClient, leverage: Any, wire: str) -> None:
    payload = client.build_update_leverage_payload(market(), leverage, deadline=PINNED_DEADLINE)
    assert payload["leverage"] == wire
    # The API derives customRisk from the string it receives.
    server_custom_risk = custom_risk_for_leverage_setting(wire, M_1_3, MAX_LEVERAGE)
    assert recover(server_custom_risk, PINNED_DEADLINE, payload["signature"]) == SIGNER_ADDRESS


@pytest.mark.parametrize("leverage", [MAX_LEVERAGE, "25", "25.00", Decimal("25.0")])
def test_payload_at_max_leverage_signs_the_reset(client: ReyaTradingClient, leverage: Any) -> None:
    payload = client.build_update_leverage_payload(market(), leverage, deadline=PINNED_DEADLINE)
    assert payload["leverage"] == "25"
    assert recover(0, PINNED_DEADLINE, payload["signature"]) == SIGNER_ADDRESS


def test_payload_defaults_deadline_and_account_without_touching_the_order_nonce(client: ReyaTradingClient) -> None:
    before = _last_nonce(client)
    payload = client.build_update_leverage_payload(market(), 5, account_id=777)
    assert payload["accountId"] == 777
    assert payload["deadline"] == OFFLINE_CLOCK_S + DEFAULT_DEADLINE_S
    assert "nonce" not in payload
    assert _last_nonce(client) == before
    custom_risk = custom_risk_from_leverage(5, M_1_3)
    assert recover(custom_risk, payload["deadline"], payload["signature"], account_id=777) == SIGNER_ADDRESS


def test_identical_inputs_sign_the_identical_payload(client: ReyaTradingClient) -> None:
    # No nonce: the API accepts a signed payload once, so repeating an update
    # needs a different deadline to be a different payload.
    first = client.build_update_leverage_payload(market(), 10, deadline=PINNED_DEADLINE)
    assert client.build_update_leverage_payload(market(), 10, deadline=PINNED_DEADLINE) == first
    later = client.build_update_leverage_payload(market(), 10, deadline=PINNED_DEADLINE + 1)
    assert later["signature"] != first["signature"]


@pytest.mark.parametrize(
    "kwargs,match",
    [
        ({"leverage": 0}, "leverage"),
        ({"leverage": MAX_LEVERAGE + 1}, "leverage"),
        ({"leverage": "0.99"}, "at least 1"),
        ({"leverage": "05.3"}, "leading zeros"),
        ({"leverage": "25.01"}, "from 1 to"),
        ({"leverage": "5.345"}, "two decimal places"),
        ({"leverage": "1e1"}, "plain decimal"),
        ({"leverage": "-5"}, "plain decimal"),
        ({"leverage": 2.0}, "float"),
        ({"leverage": 5.34}, "float"),
        ({"deadline": OFFLINE_CLOCK_S}, "passed"),
        ({"deadline": OFFLINE_CLOCK_S + UPDATE_LEVERAGE_MAX_DEADLINE_S + 1}, "300 seconds"),
        ({"deadline": float(OFFLINE_CLOCK_S + 60)}, "deadline"),
        ({"market": market(imMultiplier="1.3e0")}, "imMultiplier"),
    ],
)
def test_payload_rejections_happen_before_signing(
    client: ReyaTradingClient, kwargs: dict[str, Any], match: str
) -> None:
    arguments: dict[str, Any] = {"market": market(), "leverage": 10, **kwargs}
    with patch.object(client.signature_generator, "sign_set_account_market_custom_risk") as sign:
        with pytest.raises(ValueError, match=match):
            client.build_update_leverage_payload(**arguments)
    sign.assert_not_called()


def test_payload_requires_an_account(client: ReyaTradingClient) -> None:
    client.config.account_id = None
    with pytest.raises(ValueError, match="account_id"):
        client.build_update_leverage_payload(market(), 10)


def test_deadline_at_the_limit_is_accepted(client: ReyaTradingClient) -> None:
    deadline = OFFLINE_CLOCK_S + UPDATE_LEVERAGE_MAX_DEADLINE_S
    assert client.build_update_leverage_payload(market(), 10, deadline=deadline)["deadline"] == deadline


# ============================================================================
# Client methods, HTTP transport mocked
# ============================================================================


class FakeResponse:
    """The slice of ``sdk.open_api.rest.RESTResponse`` the generated client reads."""

    def __init__(self, status: int, body: Any) -> None:
        self.status = status
        self.reason = "OK" if status == 200 else "Bad Request"
        self.data = json.dumps(body).encode()
        self._headers = {"content-type": "application/json"}

    async def read(self) -> bytes:
        return self.data

    def getheaders(self) -> dict[str, str]:
        return self._headers

    def getheader(self, name: str, default: str | None = None) -> str | None:
        return self._headers.get(name, default)


def transport(routes: dict[tuple[str, str], tuple[int, Any]]) -> AsyncMock:
    """A stand-in for ``RESTClientObject.request`` that answers by (method, url)."""

    async def request(method: str, url: str, **_: Any) -> FakeResponse:
        status, body = routes[(method, url.split("?")[0])]
        return FakeResponse(status, body)

    return AsyncMock(side_effect=request)


async def test_update_leverage_posts_exactly_what_the_api_expects(client: ReyaTradingClient) -> None:
    sender = transport(
        {
            ("GET", f"{API_URL}/perpMarketDefinitions"): (
                200,
                [market_payload(symbol="BTCRUSDPERP", marketId=1), market_payload()],
            ),
            ("POST", f"{API_URL}/updateLeverage"): (
                200,
                {"accountId": ACCOUNT_ID, "symbol": SYMBOL, "leverage": "5.34", "txHash": TX_HASH},
            ),
        }
    )
    with patch.object(client._api_client.rest_client, "request", sender):
        response = await client.update_leverage(SYMBOL, "5.34", deadline=PINNED_DEADLINE)

    assert isinstance(response, UpdateLeverageResponse)
    assert (response.account_id, response.symbol, response.leverage, response.tx_hash) == (
        ACCOUNT_ID,
        SYMBOL,
        "5.34",
        TX_HASH,
    )

    post = sender.await_args_list[-1]
    assert post.args == ("POST", f"{API_URL}/updateLeverage")
    body = post.kwargs["body"]
    assert body == {
        "accountId": ACCOUNT_ID,
        "symbol": SYMBOL,
        "leverage": "5.34",
        "deadline": PINNED_DEADLINE,
        "signature": body["signature"],
        "signerWallet": SIGNER_ADDRESS,
    }
    # What the API does with the body: derive customRisk from its own market
    # definition (imMultiplier 1.3, maxLeverage 25) and recover the signer.
    server_custom_risk = custom_risk_for_leverage_setting(body["leverage"], M_1_3, MAX_LEVERAGE)
    assert server_custom_risk == 20_750_605_855_439_162
    assert recover(server_custom_risk, body["deadline"], body["signature"]) == SIGNER_ADDRESS


async def test_update_leverage_keeps_the_account_configured_when_it_was_called(client: ReyaTradingClient) -> None:
    async def request(method: str, _url: str, **_: Any) -> FakeResponse:
        if method == "GET":
            # Another coroutine switches the shared client's account while the
            # market definition is being fetched.
            client.config.account_id = 777
            return FakeResponse(200, [market_payload()])
        return FakeResponse(200, {"accountId": ACCOUNT_ID, "symbol": SYMBOL, "leverage": "10", "txHash": TX_HASH})

    sender = AsyncMock(side_effect=request)
    with patch.object(client._api_client.rest_client, "request", sender):
        await client.update_leverage(SYMBOL, "10", deadline=PINNED_DEADLINE)

    body = sender.await_args_list[-1].kwargs["body"]
    assert body["accountId"] == ACCOUNT_ID
    server_custom_risk = custom_risk_for_leverage_setting("10", M_1_3, MAX_LEVERAGE)
    assert recover(server_custom_risk, PINNED_DEADLINE, body["signature"], account_id=ACCOUNT_ID) == SIGNER_ADDRESS


async def test_update_leverage_refuses_a_symbol_that_is_not_a_perp_market(client: ReyaTradingClient) -> None:
    sender = transport({("GET", f"{API_URL}/perpMarketDefinitions"): (200, [market_payload()])})
    with patch.object(client._api_client.rest_client, "request", sender):
        with pytest.raises(ValueError, match="not a perp market"):
            await client.update_leverage("WETHRUSD", 2)
    assert [call.args[0] for call in sender.await_args_list] == ["GET"]


@pytest.mark.parametrize(
    "code",
    [
        "LEVERAGE_UPDATE_ALREADY_SUBMITTED_ERROR",
        "LEVERAGE_UPDATE_IN_PROGRESS_ERROR",
        "LEVERAGE_NOT_ALLOWED_ERROR",
        "UPDATE_LEVERAGE_OTHER_ERROR",
        "ACCOUNT_BELOW_INITIAL_MARGIN_ERROR",
        "ORDER_OUTCOME_UNKNOWN_ERROR",
    ],
)
async def test_update_leverage_rejections_surface_as_typed_request_errors(client: ReyaTradingClient, code: str) -> None:
    sender = transport(
        {
            ("GET", f"{API_URL}/perpMarketDefinitions"): (200, [market_payload()]),
            ("POST", f"{API_URL}/updateLeverage"): (400, {"error": code, "message": "rejected"}),
        }
    )
    with patch.object(client._api_client.rest_client, "request", sender):
        with pytest.raises(BadRequestException) as raised:
            await client.update_leverage(SYMBOL, 10, deadline=PINNED_DEADLINE)
    assert raised.value.data is not None
    assert raised.value.data.error is RequestErrorCode(code)


async def test_get_leverages_reads_the_wallet_settings(client: ReyaTradingClient) -> None:
    rows = [
        {"accountId": ACCOUNT_ID, "symbol": "BTCRUSDPERP", "leverage": "5.34"},
        {"accountId": ACCOUNT_ID, "symbol": SYMBOL, "leverage": "10"},
    ]
    sender = transport({("GET", f"{API_URL}/wallet/{SIGNER_ADDRESS}/leverages"): (200, rows)})
    with patch.object(client._api_client.rest_client, "request", sender):
        leverages = await client.get_leverages(account_id=ACCOUNT_ID)

    assert all(isinstance(row, WalletLeverage) for row in leverages)
    # Passed through as the API's strings, never converted to float.
    assert [(row.account_id, row.symbol, row.leverage) for row in leverages] == [
        (ACCOUNT_ID, "BTCRUSDPERP", "5.34"),
        (ACCOUNT_ID, SYMBOL, "10"),
    ]
    assert sender.await_args is not None
    method, url = sender.await_args.args
    assert method == "GET"
    assert url == f"{API_URL}/wallet/{SIGNER_ADDRESS}/leverages?accountId={ACCOUNT_ID}"


# ============================================================================
# Generated models
# ============================================================================


def test_request_error_codes_carry_the_leverage_codes() -> None:
    codes = {
        "LEVERAGE_UPDATE_ALREADY_SUBMITTED_ERROR",
        "LEVERAGE_UPDATE_IN_PROGRESS_ERROR",
        "LEVERAGE_NOT_ALLOWED_ERROR",
        "UPDATE_LEVERAGE_OTHER_ERROR",
    }
    assert codes <= {code.value for code in RequestErrorCode}
    assert codes <= {code.value for code in WsExecRequestErrorCode}


def test_market_definition_carries_the_exact_im_multiplier() -> None:
    definition = market()
    assert definition.im_multiplier == "1.3"
    assert definition.to_dict() == market_payload()


def test_update_leverage_request_takes_leverage_as_a_two_decimal_string() -> None:
    fields: dict[str, Any] = {
        "accountId": ACCOUNT_ID,
        "symbol": SYMBOL,
        "deadline": PINNED_DEADLINE,
        "signature": "0x" + "11" * 65,
        "signerWallet": SIGNER_ADDRESS,
    }
    for leverage in ("10", "5.3", "5.34"):
        assert UpdateLeverageRequest(**fields, leverage=leverage).leverage == leverage
    rejected: tuple[Any, ...] = ("5.345", "0.5", "05.3", "1e1", "-1", 10, 5.34)
    for value in rejected:
        with pytest.raises(ValidationError):
            UpdateLeverageRequest(**fields, leverage=value)


@pytest.mark.parametrize("leverage", ["10", "5.34"])
def test_leverage_responses_carry_the_string_as_sent(leverage: str) -> None:
    response = UpdateLeverageResponse.from_dict(
        {"accountId": ACCOUNT_ID, "symbol": SYMBOL, "leverage": leverage, "txHash": TX_HASH}
    )
    assert response is not None and response.leverage == leverage
    row = WalletLeverage.from_dict({"accountId": ACCOUNT_ID, "symbol": SYMBOL, "leverage": leverage})
    assert row is not None and row.leverage == leverage
    for rejected in (10, "0.5", "05.3"):
        with pytest.raises(ValidationError):
            WalletLeverage.from_dict({"accountId": ACCOUNT_ID, "symbol": SYMBOL, "leverage": rejected})


@pytest.mark.parametrize("leverage", ["10", "5.34"])
def test_position_risk_carries_leverage_and_initial_margin(leverage: str) -> None:
    position = PositionRisk.from_dict(
        {
            "accountId": ACCOUNT_ID,
            "symbol": SYMBOL,
            "side": "B",
            "qty": "1",
            "avgEntryPrice": "2000",
            "lastTradeSequenceNumber": 7,
            "markPrice": "2000",
            "notional": "2000",
            "unrealizedPnl": "0",
            "fundingSinceChange": "0",
            "fundingSinceOpen": "0",
            "liquidationMarginRequirement": "40",
            "initialMarginRequirement": "200",
            "leverage": leverage,
            "liquidationPrice": None,
            "hasCorrelatedCollateral": False,
            "updatedAt": 1,
            "pricesUpdatedAt": 1,
        }
    )
    assert position is not None
    assert position.leverage == leverage
    assert position.initial_margin_requirement == "200"
