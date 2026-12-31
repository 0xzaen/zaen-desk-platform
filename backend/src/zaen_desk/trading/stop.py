"""Audited stop path. Adapted from Latent trading/stopping.py."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from zaen_desk.audit import audit
from zaen_desk.models import Automation, Order, UserKillSwitch, utcnow


async def stop_automation(
    session: AsyncSession,
    *,
    user_id: str,
    automation: Automation,
    reason: str,
    flatten: bool = False,
) -> Automation:
    if automation.user_id != user_id:
        raise PermissionError("not your automation")
    automation.status = "halted" if reason else "stopped"
    automation.halt_reason = reason or None
    orders = await session.scalars(
        select(Order).where(
            Order.user_id == user_id,
            Order.automation_id == automation.id,
            Order.state.in_(["accepted", "working", "partially_filled"]),
        )
    )
    for order in orders:
        order.state = "cancelled"
    await audit(
        session,
        user_id=user_id,
        actor=f"user:{user_id}",
        action="automation.stop",
        reason=reason or "user stop",
        payload={"automation_id": automation.id, "flatten": flatten},
    )
    await session.flush()
    return automation


async def set_kill_switch(
    session: AsyncSession, *, user_id: str, engaged: bool, reason: str = ""
) -> UserKillSwitch:
    row = await session.get(UserKillSwitch, user_id)
    if row is None:
        row = UserKillSwitch(user_id=user_id, engaged=engaged, reason=reason, updated_at=utcnow())
        session.add(row)
    else:
        row.engaged = engaged
        row.reason = reason
        row.updated_at = utcnow()
    if engaged:
        autos = await session.scalars(
            select(Automation).where(Automation.user_id == user_id, Automation.status == "running")
        )
        for auto in autos:
            await stop_automation(
                session, user_id=user_id, automation=auto, reason=reason or "kill switch"
            )
    await audit(
        session,
        user_id=user_id,
        actor=f"user:{user_id}",
        action="kill_switch",
        reason=reason or ("engaged" if engaged else "cleared"),
        payload={"engaged": engaged},
    )
    await session.flush()
    return row
