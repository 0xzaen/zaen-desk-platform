"""Live promotion: flag, per-version approval, caps, paper history."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from zaen_desk.config import get_settings
from zaen_desk.core.ids import IdPrefix, new_id
from zaen_desk.core.venues import require_live_venue
from zaen_desk.models import Account, Approval, Automation, Fill, StrategyVersion, utcnow


class LiveBlocked(Exception):
    pass


async def approve_version(
    session: AsyncSession, *, user_id: str, version: StrategyVersion
) -> Approval:
    if version.user_id != user_id:
        raise PermissionError("not your version")
    if not version.confirmed:
        raise LiveBlocked("confirm the spec first")
    version.state = "approved"
    approval = Approval(
        id=new_id(IdPrefix.APPROVAL),
        user_id=user_id,
        version_id=version.id,
        kind="go_live",
        state="approved",
        created_at=utcnow(),
    )
    session.add(approval)
    await session.flush()
    return approval


async def promote_to_live(
    session: AsyncSession,
    *,
    user_id: str,
    paper: Automation,
    connection_id: str,
) -> Automation:
    settings = get_settings()
    if not settings.live_trading_enabled:
        raise LiveBlocked("live trading is disabled on this server pending legal review")
    if paper.user_id != user_id or paper.stage != "paper":
        raise LiveBlocked("promote a paper automation you own")
    version = await session.get(StrategyVersion, paper.version_id)
    if version is None or version.state != "approved":
        raise LiveBlocked("approve this exact strategy version before live")
    account = await session.get(Account, paper.account_id)
    if account is None:
        raise LiveBlocked("missing account")
    require_live_venue(account.venue)
    fills = await session.scalar(
        select(func.count()).select_from(Fill).where(
            Fill.user_id == user_id, Fill.account_id == paper.account_id, Fill.book == "paper"
        )
    )
    if int(fills or 0) < settings.min_paper_trades_for_live:
        raise LiveBlocked("paper trade at least once before live")
    live_account = Account(
        id=new_id(IdPrefix.ACCOUNT),
        user_id=user_id,
        venue=account.venue,
        kind="venue_live",
        connection_id=connection_id,
        cash=account.cash,
        created_at=utcnow(),
    )
    session.add(live_account)
    live = Automation(
        id=new_id(IdPrefix.AUTOMATION),
        user_id=user_id,
        strategy_id=paper.strategy_id,
        version_id=paper.version_id,
        account_id=live_account.id,
        stage="live",
        status="stopped",
        stop_policy=paper.stop_policy,
        max_order_notional=paper.max_order_notional,
        max_position_notional=min(paper.max_position_notional, paper.max_position_notional),
        max_daily_loss=paper.max_daily_loss,
        max_total_loss=paper.max_total_loss,
        created_at=utcnow(),
    )
    session.add(live)
    await session.flush()
    return live
