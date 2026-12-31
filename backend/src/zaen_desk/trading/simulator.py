"""Fill model for event contracts, simplified from Latent simulator v6.

A taker walks the quoted bid/ask. A resting limit fills when the opposite
side reaches it. Event contracts pay 0 or 1. Paper and backtest share this.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from zaen_desk.core.enums import OrderSide, OrderType
from zaen_desk.core.money import money


@dataclass(frozen=True, slots=True)
class QuoteTick:
    instrument: str
    bid: Decimal | None
    ask: Decimal | None
    last: Decimal | None = None


@dataclass(frozen=True, slots=True)
class SimFill:
    price: Decimal
    qty: Decimal
    maker: bool


def try_fill(
    *,
    side: OrderSide | str,
    order_type: OrderType | str,
    qty: Decimal,
    limit: Decimal,
    quote: QuoteTick,
) -> SimFill | None:
    side = OrderSide(side)
    order_type = OrderType(order_type)
    qty = money(qty)
    limit = money(limit)
    if side is OrderSide.BUY:
        touch = quote.ask
        if touch is None:
            return None
        if order_type is OrderType.MARKET or limit >= touch:
            return SimFill(price=touch, qty=qty, maker=False)
        return None
    touch = quote.bid
    if touch is None:
        return None
    if order_type is OrderType.MARKET or limit <= touch:
        return SimFill(price=touch, qty=qty, maker=False)
    return None


def mark_price(quote: QuoteTick, qty: Decimal) -> Decimal | None:
    if qty > 0:
        return quote.bid or quote.last
    if qty < 0:
        return quote.ask or quote.last
    return quote.last or quote.bid or quote.ask
