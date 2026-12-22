"""The written form of a decimal (tokens.md, 8.12; generated-layout.md, 2.4).

    fixed("4.50", 1)   -> "4.5"
    fixed("0.125", 2)  -> "0.13"
    fixed("-0.001", 2) -> "0.00"

Exactly `scale` decimals, rounded half up away from zero; no exponent, no "+", no thousands
separator; a zero is written without a minus sign. A float is refused: a value must never pass
through binary floating point. The query API writes every decimal of a graph template with it,
and the projection builder every decimal of a chunk text.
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
