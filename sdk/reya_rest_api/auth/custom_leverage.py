"""Leverage to custom-risk conversion for POST /v2/updateLeverage.

A leverage update does not sign the leverage. It signs `customRisk`, the SD1x18
risk value Core stores for the (account, market) pair. The client and the server
derive it from the leverage with the same integer-only rule, and the server
verifies the signature over its own value, so a client that rounds differently
gets UNAUTHORIZED_SIGNATURE_ERROR. Every step here is integer arithmetic on the
exact multiplier and on the leverage in hundredths; no float is involved.

Leverage has at most two decimal places (``"10"``, ``"5.3"``, ``"5.34"``) and
travels as that decimal string. It is taken as an ``int``, a ``str`` or a
``decimal.Decimal``; a ``float`` is refused, because its binary value is not
the decimal the caller wrote and the signed value must be exact.

Mirrors `packages/common/src/utils/custom-leverage.ts` in reya-off-chain-monorepo
(`customRiskFromLeverage`, `customRiskForLeverageSetting`, `parseImMultiplier`),
with leverage in hundredths as POST /v2/updateLeverage specifies since
reya-api-specs#144.
"""

from typing import Any, Union

import re
from decimal import Decimal

_E18 = 10**18
_E58 = 10**58

# Leverage is handled in hundredths ("5.34" is 534): two decimal places at most.
LEVERAGE_DECIMALS = 2
_LEVERAGE_SCALE: int = 10**LEVERAGE_DECIMALS

# What a leverage may be given as. A float is refused at runtime (see the module
# docstring), so it is not part of the type either.
LeverageInput = Union[int, str, Decimal]

# The largest custom risk value Core accepts: 1 (SD1x18, 1e18). Zero is the
# reset, so a leverage setting signs a value in (0, MAX_CUSTOM_RISK_E18].
MAX_CUSTOM_RISK_E18 = _E18

# The value signed at the market's `maxLeverage`: it clears the account's
# setting, which returns the market to its default initial margin.
RESET_CUSTOM_RISK = 0

# `MarketDefinition.imMultiplier` is published as a plain decimal with at most 18
# fractional digits (the multiplier is stored on chain as a raw 1e18 integer).
# Exponent notation is refused rather than interpreted, as the API's own parser does.
_IM_MULTIPLIER_PATTERN = re.compile(r"\d+(\.\d{1,18})?")

# A plain decimal string: ASCII digits, an optional fraction, no sign, exponent or
# spaces. `parse_leverage` then applies the rest of the shared `Leverage` schema,
# `^[1-9]\d*(\.\d{1,2})?$` (at least 1, no leading zeros, at most two decimal
# places), one rule at a time so the error names the one that failed.
_PLAIN_DECIMAL_PATTERN = re.compile(r"[0-9]+(\.[0-9]+)?")

# A `Decimal` leverage with more whole digits than this is refused before its
# exponent is applied. It is far above any market's `maxLeverage`; the bound only
# stops a value such as `Decimal("1E+1000000000")` from being expanded.
_MAX_DECIMAL_WHOLE_DIGITS = 100


def _require_whole_number(name: str, value: Any) -> None:
    # `bool` is an `int` subclass: `True` would otherwise sign leverage 1.
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be a whole number (got {value!r})")


def parse_im_multiplier(im_multiplier: str) -> int:
    """Return the raw 1e18 integer of a published ``imMultiplier``, exactly.

    ``"1.3"`` is ``1300000000000000000`` and ``"2"`` is ``2 * 10**18``. The
    digits are read from the ``Decimal`` tuple, so no context precision or
    rounding is involved however many digits the value has.
    """
    if not isinstance(im_multiplier, str) or not _IM_MULTIPLIER_PATTERN.fullmatch(im_multiplier):
        raise ValueError(f"imMultiplier must be a positive decimal with at most 18 decimals (got {im_multiplier!r})")
    _sign, digits, exponent = Decimal(im_multiplier).as_tuple()
    # The pattern admits only finite values with exponent in [-18, 0].
    assert isinstance(exponent, int)
    value: int = int("".join(map(str, digits))) * 10 ** (18 + exponent)
    if value <= 0:
        raise ValueError(f"imMultiplier must be positive (got {im_multiplier!r})")
    return value


def parse_leverage(leverage: LeverageInput) -> int:
    """Return ``leverage`` in hundredths, exactly: ``"5.34"`` is ``534``, ``10`` is ``1000``.

    Takes an ``int``, a ``str`` matching the API's ``Leverage`` schema
    ``^[1-9]\\d*(\\.\\d{1,2})?$`` (at least 1, no leading zeros, at most two
    decimal places; no sign, exponent or spaces), or a finite ``Decimal`` whose
    value is at least 1 with at most two decimal places (``Decimal("5.340")`` is
    5.34). The value is read from the digits, so no ``Decimal`` context
    precision or rounding is involved.

    Raises ``ValueError`` naming the rule for a ``float`` or ``bool``, a string
    that is not a plain decimal or has a leading zero, a value with more than two
    decimal places, or a value below 1. The market's ``maxLeverage`` is checked
    by :func:`custom_risk_for_leverage_setting`.
    """
    if isinstance(leverage, bool):
        raise ValueError(f"leverage must be a number, not a bool (got {leverage!r})")
    if isinstance(leverage, float):
        raise ValueError(
            f"leverage must be an int, a str or a Decimal, not a float (got {leverage!r}); "
            "pass a string such as '5.34' so the signed value is exact"
        )
    hundredths: int
    if isinstance(leverage, int):
        hundredths = leverage * _LEVERAGE_SCALE
    elif isinstance(leverage, str):
        if not _PLAIN_DECIMAL_PATTERN.fullmatch(leverage):
            raise ValueError(
                f"leverage must be a plain decimal string with at most two decimal places, such as '5.34' "
                f"(no sign, exponent or spaces; got {leverage!r})"
            )
        whole, _, fraction = leverage.partition(".")
        if len(fraction) > LEVERAGE_DECIMALS:
            raise ValueError(f"leverage must have at most two decimal places (got {leverage!r})")
        if len(whole) > 1 and whole.startswith("0"):
            raise ValueError(f"leverage must not have leading zeros (got {leverage!r})")
        hundredths = int(whole) * _LEVERAGE_SCALE + int(fraction.ljust(LEVERAGE_DECIMALS, "0"))
    elif isinstance(leverage, Decimal):
        if not leverage.is_finite():
            raise ValueError(f"leverage must be a finite number (got {leverage!r})")
        sign, digits, exponent = leverage.as_tuple()
        # A finite Decimal has an int exponent.
        assert isinstance(exponent, int)
        coefficient = int("".join(map(str, digits)))
        # Drop trailing zeros so the exponent alone gives the decimal places,
        # and check the size before raising 10 to it: an exponent such as
        # `1E-1000000000` or `1E+1000000000` must be refused, not computed.
        while coefficient and coefficient % 10 == 0:
            coefficient //= 10
            exponent += 1
        if coefficient and exponent < -LEVERAGE_DECIMALS:
            raise ValueError(f"leverage must have at most two decimal places (got {leverage!r})")
        if coefficient and len(str(coefficient)) + exponent > _MAX_DECIMAL_WHOLE_DIGITS:
            raise ValueError(f"leverage is too large (got {leverage!r})")
        hundredths = coefficient * 10 ** (exponent + LEVERAGE_DECIMALS) if coefficient else 0
        if sign:
            hundredths = -hundredths
    else:
        raise ValueError(f"leverage must be an int, a str or a Decimal (got {leverage!r})")
    if hundredths < _LEVERAGE_SCALE:
        raise ValueError(f"leverage must be at least 1 (got {leverage!r})")
    return hundredths


def format_leverage(leverage_e2: int) -> str:
    """Return the canonical wire string of a leverage given in hundredths, which
    matches the API's ``Leverage`` schema.

    No leading or trailing zeros and no exponent: ``1000`` is ``"10"``, ``530``
    is ``"5.3"``, ``534`` is ``"5.34"``.
    """
    _require_whole_number("leverage_e2", leverage_e2)
    if leverage_e2 < _LEVERAGE_SCALE:
        raise ValueError(f"leverage must be at least 1 (got {leverage_e2} hundredths)")
    whole, hundredths = divmod(leverage_e2, _LEVERAGE_SCALE)
    if hundredths == 0:
        return str(whole)
    return f"{whole}.{hundredths:02d}".rstrip("0")


def custom_risk_from_leverage(leverage: LeverageInput, im_multiplier_e18: int) -> int:
    """Return the custom risk value (SD1x18, raw 1e18 units) that caps a market
    at ``leverage`` (at least 1, at most two decimal places).

    Core keeps the value ``d`` in the units of the market's risk-matrix cell, so
    the initial margin rate it implies is ``imMultiplier * sqrt(d)`` and the
    leverage is ``1 / (imMultiplier * sqrt(d))``. Solving for ``d`` with
    ``m = im_multiplier_e18 / 1e18`` and the leverage in hundredths
    ``C = 100 * L``::

        d = (1 / (m * L))**2 * 1e18 = 10**58 / (im_multiplier_e18**2 * C**2)

    rounded up, so the stored value never allows more leverage than requested
    (a larger ``d`` is a larger margin). For a whole-number leverage this is
    ``ceil(10**54 / (im_multiplier_e18**2 * L**2))``.

    Raises ``ValueError`` for a leverage :func:`parse_leverage` refuses, a
    non-positive multiplier, or a pair whose value would exceed 1
    (``m * L < 1``), which Core rejects with ``InvalidCustomRisk``.
    """
    leverage_e2 = parse_leverage(leverage)
    _require_whole_number("im_multiplier_e18", im_multiplier_e18)
    if im_multiplier_e18 <= 0:
        raise ValueError(f"im_multiplier_e18 must be a positive raw 1e18 integer (got {im_multiplier_e18})")

    denominator = im_multiplier_e18 * im_multiplier_e18 * leverage_e2 * leverage_e2
    custom_risk = -(-_E58 // denominator)  # ceiling division, integers only
    if not 0 < custom_risk <= MAX_CUSTOM_RISK_E18:
        raise ValueError(
            f"leverage {format_leverage(leverage_e2)} with imMultiplier {im_multiplier_e18} (1e18) needs a custom "
            f"risk value of {custom_risk}, outside (0, {MAX_CUSTOM_RISK_E18}]"
        )
    return custom_risk


def custom_risk_for_leverage_setting(leverage: LeverageInput, im_multiplier_e18: int, max_leverage: int) -> int:
    """Return the ``customRisk`` a POST /v2/updateLeverage request signs.

    Below the market's ``max_leverage`` it is :func:`custom_risk_from_leverage`;
    at ``max_leverage`` it is ``0``, the reset to the market's default. The
    server derives the value from this same rule.

    Raises ``ValueError`` for a leverage :func:`parse_leverage` refuses (which
    includes one below 1) or above ``max_leverage``, or a maximum that is not a
    positive whole number.
    """
    _require_whole_number("max_leverage", max_leverage)
    if max_leverage <= 0:
        raise ValueError(f"max_leverage must be a positive whole number (got {max_leverage})")
    leverage_e2 = parse_leverage(leverage)
    if leverage_e2 > max_leverage * _LEVERAGE_SCALE:
        raise ValueError(f"leverage must be from 1 to the market's maxLeverage {max_leverage} (got {leverage!r})")
    if leverage_e2 == max_leverage * _LEVERAGE_SCALE:
        return RESET_CUSTOM_RISK
    return custom_risk_from_leverage(leverage, im_multiplier_e18)


def canonical_leverage(leverage: LeverageInput) -> str:
    """Return ``leverage`` as the wire string the API takes: ``Decimal("5.30")``
    and ``"5.30"`` are ``"5.3"``, ``10`` and ``Decimal("1E+1")`` are ``"10"``.

    Raises ``ValueError`` for a leverage :func:`parse_leverage` refuses.
    """
    return format_leverage(parse_leverage(leverage))
