"""Fee schedules adapted from Latent Research trading/fees.py.

Kalshi taker: M * 0.07 * p * (1-p), M=1 by default.
Polymarket US taker: 0.11 * p * (1-p) until a live fill shows otherwise
(docs also quote 0.0695 for API; the higher figure is charged on paper).
"""

from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_HALF_EVEN, Decimal, localcontext

from zaen_desk.core.enums import Venue
from zaen_desk.core.money import MONEY_CONTEXT


def kalshi_taker_fee(qty: Decimal, price: Decimal, multiplier: Decimal = Decimal("1")) -> Decimal:
    with localcontext(MONEY_CONTEXT):
        raw = multiplier * Decimal("0.07") * qty * price * (Decimal("1") - price)
        return (raw / Decimal("0.0001")).to_integral_value(rounding=ROUND_CEILING) * Decimal(
            "0.0001"
        )


def polymarket_us_taker_fee(qty: Decimal, price: Decimal) -> Decimal:
    with localcontext(MONEY_CONTEXT):
        raw = Decimal("0.11") * qty * price * (Decimal("1") - price)
        # Nearest cent, halves to even, over the fill as a stand-in for the order.
        cents = (raw / Decimal("0.01")).to_integral_value(rounding=ROUND_HALF_EVEN)
        return cents * Decimal("0.01")


def fee_for(venue: str, qty: Decimal, price: Decimal, *, maker: bool = False) -> tuple[Decimal, bool]:
    if maker:
        return Decimal("0"), False
    if venue == Venue.KALSHI:
        return kalshi_taker_fee(qty, price), False
    if venue == Venue.POLYMARKET_US:
        return polymarket_us_taker_fee(qty, price), True
    if venue == Venue.POLYMARKET:
        with localcontext(MONEY_CONTEXT):
            raw = Decimal("0.05") * qty * price * (Decimal("1") - price)
            return raw, True
    return Decimal("0"), True
