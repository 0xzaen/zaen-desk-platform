"""Interpreter for a confirmed StrategySpec. Same logic in backtest, paper, and live."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from zaen_desk.core.money import parse_decimal
from zaen_desk.strategies.spec import Condition, StrategySpec
from zaen_desk.trading.simulator import QuoteTick


@dataclass
class Intent:
    side: str
    qty: Decimal
    price: Decimal
    reduce_only: bool = False


class SpecStrategy:
    def __init__(self, spec: dict | StrategySpec, params=None) -> None:
        self.spec = spec if isinstance(spec, StrategySpec) else StrategySpec.model_validate(spec)
        self.params = params or {}

    def on_quote(self, quote: QuoteTick, position: Decimal) -> Intent | None:
        spec = self.spec
        mid = _mid(quote)
        if mid is None:
            return None
        size = spec.size_dec()
        max_pos = parse_decimal(spec.max_position)
        if position == 0 and _holds(spec.entry, quote, mid):
            price = quote.ask or mid
            return Intent("buy", size, price, False)
        if position > 0 and _holds(spec.exit, quote, mid):
            price = quote.bid or mid
            qty = min(position, max_pos)
            return Intent("sell", qty, price, True)
        return None


def _mid(quote: QuoteTick) -> Decimal | None:
    if quote.bid is not None and quote.ask is not None:
        return (quote.bid + quote.ask) / 2
    return quote.last or quote.bid or quote.ask


def _holds(condition: Condition, quote: QuoteTick, mid: Decimal) -> bool:
    if condition.kind == "always":
        return True
    if condition.value is None:
        return False
    threshold = parse_decimal(condition.value)
    if condition.kind == "price_lte":
        return mid <= threshold
    if condition.kind == "price_gte":
        return mid >= threshold
    if condition.kind == "spread_lte":
        if quote.bid is None or quote.ask is None:
            return False
        return (quote.ask - quote.bid) <= threshold
    return False
