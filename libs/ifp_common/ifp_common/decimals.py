"""The written form of a decimal (tokens.md, 8.12; generated-layout.md, 2.4).

    fixed("4.50", 1)   -> "4.5"
    fixed("0.125", 2)  -> "0.13"
    fixed("-0.001", 2) -> "0.00"

Exactly `scale` decimals, rounded half up away from zero; no exponent, no "+", no thousands
separator; a zero is written without a minus sign. A float is refused: a value must never pass
through binary floating point. The query API writes every decimal of a graph template with it,
and the projection builder every decimal of a chunk text.

On a Neo4j slot a decimal is a scaled integer (drawing 07): to_scaled writes a decimal parameter
at its property's scale, from_scaled restores a value the slot returned.
"""

from __future__ import annotations

import decimal

_CONTEXT = decimal.Context(prec=60, rounding=decimal.ROUND_HALF_UP)


def fixed(value: "str | int | decimal.Decimal", scale: int) -> str:
    """The text of `value` with exactly `scale` decimals (see the module text)."""
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError("a decimal is given as text, an integer or a Decimal, never as a float")
    if isinstance(scale, bool) or not isinstance(scale, int) or scale < 0 or scale > 18:
        raise ValueError("the scale is a whole number from 0 to 18")
    if isinstance(value, decimal.Decimal):
        number = value
    elif isinstance(value, int):
        number = decimal.Decimal(value)
    elif isinstance(value, str):
        text = value.strip()
        try:
            number = decimal.Decimal(text)
        except decimal.InvalidOperation:
            raise ValueError("not a decimal number") from None
    else:
        raise TypeError("a decimal is given as text, an integer or a Decimal")
    if not number.is_finite():
        raise ValueError("not a finite decimal number")
    quantum = decimal.Decimal(1).scaleb(-scale)
    rounded = number.quantize(quantum, rounding=decimal.ROUND_HALF_UP, context=_CONTEXT)
    if rounded.is_zero():
        rounded = abs(rounded)  # "0.00", never "-0.00"
    return format(rounded, "f")


# ------------------------------------------------------------------ scaled integers (drawing 07)
#
# A Neo4j slot stores a decimal as a scaled integer: value x 10^scale, the scale taken from the
# compiler's map per property (ifp:weightPct 4.5, scale 1 -> 45). A decimal parameter is scaled
# at the scale of the property it is compared with, and a computed decimal (sum, + and - only,
# at one scale) comes back scaled at that scale. The import refuses a value beyond the int64
# range, so a scaled value is always a whole number within it.

INT64_MIN, INT64_MAX = -(2 ** 63), 2 ** 63 - 1


def _scale_ok(scale) -> int:
    if isinstance(scale, bool) or not isinstance(scale, int) or scale < 0 or scale > 18:
        raise ValueError("the scale is a whole number from 0 to 18")
    return scale


def to_scaled(value: "str | int | decimal.Decimal", scale: int) -> int:
    """The scaled integer of `value` at `scale`: "4.5" at 1 -> 45, "4.55" at 1 -> refused.

    The value must be exact at that scale (a parameter of 4.55 compared with a property of
    scale 1 would otherwise be rounded and the comparison changed): more decimals than the
    scale, a float, a value that is not a finite number or one beyond the int64 range is
    refused (ValueError, TypeError for a float)."""
    _scale_ok(scale)
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError("a decimal is given as text, an integer or a Decimal, never as a float")
    try:
        number = value if isinstance(value, decimal.Decimal) else decimal.Decimal(
            value.strip() if isinstance(value, str) else value)
    except (decimal.InvalidOperation, TypeError, ValueError):
        raise ValueError("not a decimal number") from None
    if not number.is_finite():
        raise ValueError("not a finite decimal number")
    scaled = number.scaleb(scale, context=_CONTEXT)
    if scaled != scaled.to_integral_value(context=_CONTEXT):
        raise ValueError("the value has more decimals than the scale of its property")
    whole = int(scaled)
    if not INT64_MIN <= whole <= INT64_MAX:
        raise ValueError("the scaled value is beyond the int64 range")
    return whole


def from_scaled(value: int, scale: int) -> decimal.Decimal:
    """The way back (tokens.md 8.12): 45 at scale 1 -> Decimal("4.5"), -5 at 2 -> Decimal("-0.05").
    Written with fixed(from_scaled(v, s), s).

    Only a whole number is taken (a float, a bool or a text would hide a value that already went
    through another form: TypeError); beyond the int64 range: ValueError."""
    _scale_ok(scale)
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError("a scaled decimal is a whole number")
    if not INT64_MIN <= value <= INT64_MAX:
        raise ValueError("the scaled value is beyond the int64 range")
    return decimal.Decimal(value).scaleb(-scale, context=_CONTEXT)
