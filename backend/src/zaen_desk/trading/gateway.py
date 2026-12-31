"""Execution gateway. Stage is enforced here. Adapted from Latent trading/gateway.py.

Live orders go to a venue adapter only when LIVE_TRADING_ENABLED is true, the
user approved that exact version, caps hold, the kill switch is off, and data
is fresh. Closing orders skip money caps.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from zaen_desk.config import get_settings
from zaen_desk.core.enums import OrderState, Stage
from zaen_desk.core.ids import IdPrefix, new_id
from zaen_desk.core.money import money
from zaen_desk.core.venues import require_live_venue
from zaen_desk.models import (
    Account,
    Automation,
    Fill,
    Order,
    Position,
    Quote,
    UserKillSwitch,
    utcnow,
)
from zaen_desk.trading.fees import fee_for
from zaen_desk.trading.ledger import apply_fill, position_of
from zaen_desk.trading.simulator import QuoteTick, try_fill


class GatewayError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


async def kill_engaged(session: AsyncSession, user_id: str) -> bool:
    row = await session.get(UserKillSwitch, user_id)
    return bool(row and row.engaged)


async def submit(
    session: AsyncSession,
    *,
    user_id: str,
    automation: Automation,
    account: Account,
    instrument: str,
    side: str,
    qty: Decimal,
    price: Decimal,
    order_type: str = "limit",
    reduce_only: bool = False,
    book: str | None = None,
    run_id: str | None = None,
    quote: QuoteTick | None = None,
) -> Order:
    if automation.user_id != user_id or account.user_id != user_id:
        raise GatewayError("forbidden", "not your automation")
    if await kill_engaged(session, user_id) and not reduce_only:
        raise GatewayError("halted", "kill switch is engaged")
    if automation.status == "halted" and not reduce_only:
        raise GatewayError("halted", automation.halt_reason or "automation is halted")

    stage = Stage(automation.stage)
    book = book or ("backtest:" + run_id if run_id and stage is Stage.BACKTEST else stage.value)
    qty = money(qty)
    price = money(price)
    if qty <= 0:
        raise GatewayError("invalid", "quantity must be positive")

    if stage is Stage.LIVE:
        settings = get_settings()
        if not settings.live_trading_enabled:
            raise GatewayError("live_disabled", "live trading is disabled on this server")
        require_live_venue(account.venue)
        await _check_stale(session, automation, live=True)
    elif stage is Stage.PAPER:
        await _check_stale(session, automation, live=False)

    notional = qty * price
    if not reduce_only:
        if notional > automation.max_order_notional:
            raise GatewayError("cap_exceeded", "order notional exceeds max_order_notional")
        pos = await position_of(
            session, user_id=user_id, account_id=account.id, instrument=instrument, book=book
        )
        projected = abs(pos.qty + (qty if side == "buy" else -qty)) * price
        if projected > automation.max_position_notional:
            raise GatewayError("cap_exceeded", "position notional exceeds max_position_notional")
        open_count = await session.scalar(
            select(func.count()).select_from(Order).where(
                Order.user_id == user_id,
                Order.automation_id == automation.id,
                Order.state.in_(["accepted", "working", "partially_filled"]),
            )
        )
        if (open_count or 0) >= automation.max_open_orders:
            raise GatewayError("cap_exceeded", "too many open orders")
        since = utcnow() - timedelta(minutes=1)
        recent = await session.scalar(
            select(func.count()).select_from(Order).where(
                Order.user_id == user_id,
                Order.automation_id == automation.id,
                Order.created_at >= since,
            )
        )
        if (recent or 0) >= automation.max_orders_per_minute:
            raise GatewayError("cap_exceeded", "order rate limit")
        pnl = await _pnl(session, user_id, account.id, book)
        if pnl < 0 and -pnl >= automation.max_daily_loss:
            raise GatewayError("daily_loss", "daily loss stop")
        if pnl < 0 and -pnl >= automation.max_total_loss:
            raise GatewayError("total_loss", "total loss stop")

    order = Order(
        id=new_id(IdPrefix.ORDER),
        user_id=user_id,
        account_id=account.id,
        automation_id=automation.id,
        run_id=run_id,
        client_order_id=new_id(IdPrefix.ORDER),
        instrument=instrument,
        side=side,
        type=order_type,
        qty=qty,
        price=price,
        filled_qty=Decimal("0"),
        state=OrderState.WORKING.value,
        book=book,
        created_at=utcnow(),
    )
    session.add(order)
    await session.flush()

    if stage is Stage.LIVE:
        # Live path records first; the worker sends. MVP leaves it working until the worker runs.
        return order

    tick = quote or await _quote(session, instrument)
    if tick is None:
        order.state = OrderState.REJECTED.value
        order.reject_reason = "no quote"
        return order
    filled = try_fill(side=side, order_type=order_type, qty=qty, limit=price, quote=tick)
    if filled is None:
        return order
    fee, assumed = fee_for(account.venue, filled.qty, filled.price, maker=filled.maker)
    fill = Fill(
        id=new_id(IdPrefix.FILL),
        user_id=user_id,
        order_id=order.id,
        account_id=account.id,
        instrument=instrument,
        side=side,
        qty=filled.qty,
        price=filled.price,
        fee=fee,
        fee_assumed=assumed,
        book=book,
        created_at=utcnow(),
    )
    session.add(fill)
    order.filled_qty = filled.qty
    order.state = OrderState.FILLED.value
    await apply_fill(session, fill=fill, account=account)
    await session.flush()
    return order


async def _check_stale(session: AsyncSession, automation: Automation, *, live: bool) -> None:
    settings = get_settings()
    limit = settings.live_stale_after_s if live else settings.paper_stale_after_s
    if automation.last_data_at is None:
        return
    from zaen_desk.models import as_utc

    age = (utcnow() - as_utc(automation.last_data_at)).total_seconds()
    if age > limit:
        automation.status = "halted"
        automation.halt_reason = f"stale data ({int(age)}s)"
        raise GatewayError("stale_data", automation.halt_reason)


async def _quote(session: AsyncSession, instrument: str) -> QuoteTick | None:
    row = await session.get(Quote, instrument)
    if row is None:
        return None
    return QuoteTick(instrument, row.bid, row.ask, row.last)


async def _pnl(session: AsyncSession, user_id: str, account_id: str, book: str) -> Decimal:
    rows = await session.scalars(
        select(Position).where(
            Position.user_id == user_id, Position.account_id == account_id, Position.book == book
        )
    )
    total = Decimal("0")
    for pos in rows:
        total += pos.realized_pnl
    return total
