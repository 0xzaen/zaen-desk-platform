"""Paper trading: same strategy code, live or synthetic quotes, simulated fills."""

from __future__ import annotations

import json
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from zaen_desk.core.ids import IdPrefix, new_id
from zaen_desk.models import Account, Automation, Quote, StrategyVersion, utcnow
from zaen_desk.strategies.runtime import SpecStrategy
from zaen_desk.strategies.spec import StrategySpec
from zaen_desk.trading.gateway import GatewayError, submit
from zaen_desk.trading.ledger import position_of
from zaen_desk.trading.simulator import QuoteTick


async def start_paper(
    session: AsyncSession, *, user_id: str, version: StrategyVersion
) -> Automation:
    if not version.confirmed:
        raise ValueError("confirm the strategy spec before paper trading")
    spec = StrategySpec.model_validate(json.loads(version.spec_json))
    account = Account(
        id=new_id(IdPrefix.ACCOUNT),
        user_id=user_id,
        venue=spec.venue,
        kind="sim",
        cash=Decimal("10000"),
        created_at=utcnow(),
    )
    session.add(account)
    automation = Automation(
        id=new_id(IdPrefix.AUTOMATION),
        user_id=user_id,
        strategy_id=version.strategy_id,
        version_id=version.id,
        account_id=account.id,
        stage="paper",
        status="running",
        max_order_notional=Decimal(spec.caps.max_order_notional),
        max_position_notional=Decimal(spec.caps.max_position_notional),
        max_daily_loss=Decimal(spec.caps.max_daily_loss),
        max_total_loss=Decimal(spec.caps.max_total_loss),
        created_at=utcnow(),
        last_data_at=utcnow(),
    )
    session.add(automation)
    await session.flush()
    return automation


async def step_paper(session: AsyncSession, automation: Automation) -> None:
    if automation.status != "running" or automation.stage != "paper":
        return
    version = await session.get(StrategyVersion, automation.version_id)
    account = await session.get(Account, automation.account_id)
    if version is None or account is None:
        return
    spec = StrategySpec.model_validate(json.loads(version.spec_json))
    quote_row = await session.get(Quote, spec.instrument)
    if quote_row is None:
        return
    automation.last_data_at = quote_row.updated_at
    tick = QuoteTick(spec.instrument, quote_row.bid, quote_row.ask, quote_row.last)
    pos = await position_of(
        session,
        user_id=automation.user_id,
        account_id=account.id,
        instrument=spec.instrument,
        book="paper",
    )
    intent = SpecStrategy(spec).on_quote(tick, pos.qty)
    if intent is None:
        return
    try:
        await submit(
            session,
            user_id=automation.user_id,
            automation=automation,
            account=account,
            instrument=spec.instrument,
            side=intent.side,
            qty=intent.qty,
            price=intent.price,
            order_type=spec.order_type,
            reduce_only=intent.reduce_only,
            book="paper",
            quote=tick,
        )
    except GatewayError:
        return
