"""Synthetic market tapes for tests and local backtests. No recorded venue data."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from zaen_desk.trading.simulator import QuoteTick


def synthetic_tape(
    instrument: str = "kalshi:KXTEST-YES",
    *,
    n: int = 40,
    start: Decimal = Decimal("0.40"),
) -> list[QuoteTick]:
    ticks: list[QuoteTick] = []
    price = start
    for i in range(n):
        # Deterministic walk: down then up, so a buy-low sell-high spec can trade.
        if i < n // 2:
            price = max(Decimal("0.05"), price - Decimal("0.01"))
        else:
            price = min(Decimal("0.95"), price + Decimal("0.015"))
        bid = (price - Decimal("0.01")).quantize(Decimal("0.01"))
        ask = (price + Decimal("0.01")).quantize(Decimal("0.01"))
        ticks.append(QuoteTick(instrument, bid, ask, price))
    return ticks


def tape_times(n: int) -> list[datetime]:
    start = datetime(2026, 12, 1, tzinfo=UTC)
    return [start + timedelta(minutes=i) for i in range(n)]
