"""Average-cost ledger, adapted from Latent trading/ledger.py."""

from __future__ import annotations

from decimal import Decimal, localcontext

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from zaen_desk.core.ids import IdPrefix, new_id
from zaen_desk.core.money import MONEY_CONTEXT
from zaen_desk.models import Account, Fill, LedgerEntry, Position, utcnow


async def position_of(
    session: AsyncSession, *, user_id: str, account_id: str, instrument: str, book: str
) -> Position:
    row = await session.scalar(
        select(Position).where(
            Position.user_id == user_id,
            Position.account_id == account_id,
            Position.instrument == instrument,
            Position.book == book,
        )
    )
    if row is None:
        row = Position(
            user_id=user_id,
            account_id=account_id,
            instrument=instrument,
            qty=Decimal("0"),
            avg_price=Decimal("0"),
            realized_pnl=Decimal("0"),
            book=book,
        )
        session.add(row)
        await session.flush()
    return row


async def apply_fill(
    session: AsyncSession,
    *,
    fill: Fill,
    account: Account,
) -> Position:
    pos = await position_of(
        session,
        user_id=fill.user_id,
        account_id=fill.account_id,
        instrument=fill.instrument,
        book=fill.book,
    )
    signed = fill.qty if fill.side == "buy" else -fill.qty
    with localcontext(MONEY_CONTEXT):
        new_qty = pos.qty + signed
        realized = Decimal("0")
        if pos.qty == 0 or (pos.qty > 0 and signed > 0) or (pos.qty < 0 and signed < 0):
            total = abs(pos.qty) * pos.avg_price + abs(signed) * fill.price
            pos.avg_price = total / abs(new_qty) if new_qty != 0 else Decimal("0")
        else:
            closed = min(abs(signed), abs(pos.qty))
            if pos.qty > 0:
                realized = (fill.price - pos.avg_price) * closed
            else:
                realized = (pos.avg_price - fill.price) * closed
            if new_qty == 0:
                pos.avg_price = Decimal("0")
            elif (pos.qty > 0 > new_qty) or (pos.qty < 0 < new_qty):
                pos.avg_price = fill.price
        pos.qty = new_qty
        pos.realized_pnl = pos.realized_pnl + realized - fill.fee
        cash_delta = (-fill.price * fill.qty if fill.side == "buy" else fill.price * fill.qty) - fill.fee
        account.cash = account.cash + cash_delta
    session.add(
        LedgerEntry(
            id=new_id(IdPrefix.LEDGER),
            user_id=fill.user_id,
            account_id=fill.account_id,
            book=fill.book,
            kind="fill",
            amount=cash_delta,
            instrument=fill.instrument,
            ref=fill.id,
            created_at=utcnow(),
        )
    )
    await session.flush()
    return pos
