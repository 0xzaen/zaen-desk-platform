"""Exact decimals. Adapted from Latent Research core/money.py. Never use floats for money."""

from __future__ import annotations

import re
from decimal import Context, Decimal, localcontext

PRECISION = 38
SCALE = 18
MONEY_CONTEXT = Context(prec=2 * PRECISION)
_DECIMAL = re.compile(r"-?[0-9]+(\.[0-9]+)?")


def format_decimal(value: Decimal) -> str:
    return format(value, "f")


def parse_decimal(value: object) -> Decimal:
    if isinstance(value, bool | float):
        raise ValueError("amounts are decimal strings, never floats")
    if isinstance(value, str):
        if not _DECIMAL.fullmatch(value):
            raise ValueError(f"not a decimal string: {value!r}")
        result = Decimal(value)
    elif isinstance(value, int | Decimal):
        result = Decimal(value)
    else:
        raise ValueError("expected a decimal string")
    if not result.is_finite():
        raise ValueError("an amount must be finite")
    return result


def money(value: object) -> Decimal:
    with localcontext(MONEY_CONTEXT):
        return parse_decimal(value)
