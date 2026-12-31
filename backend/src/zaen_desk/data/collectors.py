"""Public collectors for Kalshi, Polymarket US, and Polymarket international.

Adapted from Latent data/collectors. Public endpoints only; no keys.
Collected quotes live in the database at runtime and are never committed.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from zaen_desk.models import Quote, utcnow
from zaen_desk.venues.kalshi import PROD_READ
from zaen_desk.venues.polymarket_us import GATEWAY

POLYMARKET_GAMMA = "https://gamma-api.polymarket.com"


def _dec(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, dict) and "value" in value:
        value = value["value"]
    try:
        return Decimal(str(value))
    except Exception:
        return None


async def upsert_quote(
    session: AsyncSession,
    *,
    instrument: str,
    venue: str,
    bid: Decimal | None,
    ask: Decimal | None,
    last: Decimal | None,
    title: str = "",
) -> Quote:
    row = await session.get(Quote, instrument)
    if row is None:
        row = Quote(instrument=instrument, venue=venue)
        session.add(row)
    row.bid = bid
    row.ask = ask
    row.last = last
    row.title = title[:300]
    row.updated_at = utcnow()
    await session.flush()
    return row


async def collect_kalshi(session: AsyncSession, *, limit: int = 20) -> int:
    async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
        response = await client.get(f"{PROD_READ}/markets", params={"limit": limit, "status": "open"})
        response.raise_for_status()
        data = response.json()
    count = 0
    for market in data.get("markets") or []:
        ticker = market.get("ticker")
        if not ticker:
            continue
        bid = _dec(market.get("yes_bid_dollars") or market.get("yes_bid"))
        ask = _dec(market.get("yes_ask_dollars") or market.get("yes_ask"))
        last = _dec(market.get("last_price_dollars") or market.get("last_price"))
        if bid is not None and bid > 1:
            bid = bid / Decimal("100")
        if ask is not None and ask > 1:
            ask = ask / Decimal("100")
        if last is not None and last > 1:
            last = last / Decimal("100")
        await upsert_quote(
            session,
            instrument=f"kalshi:{ticker}",
            venue="kalshi",
            bid=bid,
            ask=ask,
            last=last,
            title=str(market.get("title") or ticker),
        )
        count += 1
    return count


async def collect_polymarket_us(session: AsyncSession, *, limit: int = 20) -> int:
    async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
        response = await client.get(
            f"{GATEWAY}/v1/events", params={"active": "true", "closed": "false", "limit": limit}
        )
        response.raise_for_status()
        data = response.json()
    count = 0
    events = data.get("events") or data if isinstance(data, list) else data.get("events") or []
    for event in events:
        for market in event.get("markets") or []:
            slug = market.get("slug")
            if not slug:
                continue
            bid = _dec(market.get("bestBidQuote") or market.get("bestBid"))
            ask = _dec(market.get("bestAskQuote") or market.get("bestAsk"))
            last = _dec(market.get("lastTradePx") or market.get("currentPx"))
            await upsert_quote(
                session,
                instrument=f"polymarket_us:{slug}",
                venue="polymarket_us",
                bid=bid,
                ask=ask,
                last=last,
                title=str(market.get("question") or market.get("title") or slug),
            )
            count += 1
    return count


async def collect_polymarket_international(session: AsyncSession, *, limit: int = 10) -> int:
    """Data and backtests only. No order path."""
    async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
        response = await client.get(
            f"{POLYMARKET_GAMMA}/markets", params={"limit": limit, "active": "true"}
        )
        response.raise_for_status()
        data = response.json()
    count = 0
    rows = data if isinstance(data, list) else data.get("markets") or []
    for market in rows:
        slug = market.get("slug") or market.get("conditionId")
        if not slug:
            continue
        bid = _dec(market.get("bestBid"))
        ask = _dec(market.get("bestAsk"))
        last = _dec(market.get("lastTradePrice"))
        await upsert_quote(
            session,
            instrument=f"polymarket:{slug}",
            venue="polymarket",
            bid=bid,
            ask=ask,
            last=last,
            title=str(market.get("question") or slug),
        )
        count += 1
    return count
