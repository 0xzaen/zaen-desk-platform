"""Reconcile books with a venue snapshot. Adapted from Latent trading/recon.py."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from zaen_desk.core.ids import IdPrefix, new_id
from zaen_desk.models import Account, Position, Reconciliation, utcnow


async def reconcile_account(
    session: AsyncSession,
    *,
    user_id: str,
    account: Account,
    venue_cash: Decimal | None,
    venue_positions: dict[str, Decimal] | None,
    book: str = "live",
) -> Reconciliation:
    if account.user_id != user_id:
        raise PermissionError("not your account")
    if venue_cash is None or venue_positions is None:
        row = Reconciliation(
            id=new_id(IdPrefix.AUDIT),
            user_id=user_id,
            account_id=account.id,
            status="unknown",
            detail="venue could not be read",
            created_at=utcnow(),
        )
        session.add(row)
        await session.flush()
        return row
    mismatches: list[str] = []
    if abs(account.cash - venue_cash) > Decimal("0.01"):
        mismatches.append(f"cash books {account.cash} venue {venue_cash}")
    held = await session.scalars(
        select(Position).where(
            Position.user_id == user_id, Position.account_id == account.id, Position.book == book
        )
    )
    books = {p.instrument: p.qty for p in held}
    keys = set(books) | set(venue_positions)
    for key in keys:
        if books.get(key, Decimal("0")) != venue_positions.get(key, Decimal("0")):
            mismatches.append(
                f"{key} books {books.get(key, 0)} venue {venue_positions.get(key, 0)}"
            )
    status = "mismatch" if mismatches else "matched"
    row = Reconciliation(
        id=new_id(IdPrefix.AUDIT),
        user_id=user_id,
        account_id=account.id,
        status=status,
        detail="; ".join(mismatches),
        created_at=utcnow(),
    )
    session.add(row)
    await session.flush()
    return row
