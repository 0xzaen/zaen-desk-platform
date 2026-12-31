"""Event-driven backtest through the same gateway and simulator as paper."""

from __future__ import annotations

import json
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from zaen_desk.core.ids import IdPrefix, new_id
from zaen_desk.data.synthetic import synthetic_tape
from zaen_desk.models import Account, Automation, Fill, Run, StrategyVersion, utcnow
from zaen_desk.strategies.runtime import SpecStrategy
from zaen_desk.strategies.spec import StrategySpec
from zaen_desk.trading.gateway import GatewayError, submit


async def run_backtest(
    session: AsyncSession,
    *,
    user_id: str,
    version: StrategyVersion,
    tape=None,
) -> Run:
    spec = StrategySpec.model_validate(json.loads(version.spec_json))
    strategy = SpecStrategy(spec)
    tape = tape or synthetic_tape(spec.instrument)
    tries = await session.scalar(
        select(func.count()).select_from(Run).where(
            Run.user_id == user_id, Run.strategy_id == version.strategy_id, Run.kind == "backtest"
        )
    )
    run = Run(
        id=new_id(IdPrefix.RUN),
        user_id=user_id,
        strategy_id=version.strategy_id,
        version_id=version.id,
        kind="backtest",
        status="running",
        try_number=int(tries or 0) + 1,
        created_at=utcnow(),
    )
    session.add(run)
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
        stage="backtest",
        status="running",
        max_order_notional=Decimal(spec.caps.max_order_notional),
        max_position_notional=Decimal(spec.caps.max_position_notional),
        max_daily_loss=Decimal(spec.caps.max_daily_loss),
        max_total_loss=Decimal(spec.caps.max_total_loss),
        max_open_orders=spec.caps.max_open_orders,
        max_orders_per_minute=spec.caps.max_orders_per_minute,
        created_at=utcnow(),
    )
    session.add(automation)
    await session.flush()

    warnings: list[str] = []
    position = Decimal("0")
    fees_assumed = 0
    book = f"backtest:{run.id}"
    for tick in tape:
        intent = strategy.on_quote(tick, position)
        automation.last_data_at = utcnow()
        if intent is None:
            continue
        try:
            order = await submit(
                session,
                user_id=user_id,
                automation=automation,
                account=account,
                instrument=spec.instrument,
                side=intent.side,
                qty=intent.qty,
                price=intent.price,
                order_type=spec.order_type,
                reduce_only=intent.reduce_only,
                book=book,
                run_id=run.id,
                quote=tick,
            )
        except GatewayError as error:
            warnings.append(error.message)
            continue
        if order.state == "rejected":
            warnings.append(order.reject_reason or "order rejected")
            continue
        if order.state == "filled":
            position = position + (order.filled_qty if order.side == "buy" else -order.filled_qty)

    fills = list(
        await session.scalars(select(Fill).where(Fill.user_id == user_id, Fill.book == book))
    )
    fees_assumed = sum(1 for f in fills if f.fee_assumed)
    pnl = account.cash - Decimal("10000")
    wins = 0
    result = {
        "net_after_fees": str(pnl),
        "trades": len(fills),
        "sample_size": len(tape),
        "fees_assumed_fills": fees_assumed,
        "ending_cash": str(account.cash),
        "evidence": "backtest",
        "warnings_first": True,
        "win_rate": None if not fills else wins,
        "max_drawdown": None,
        "note": "Hypothetical results on a synthetic tape unless live history was collected.",
    }
    if not fills:
        warnings.append("no fills: the entry condition never met a quote")
    run.warnings_json = json.dumps(warnings)
    run.result_json = json.dumps(result)
    run.status = "done"
    run.finished_at = utcnow()
    automation.status = "stopped"
    await session.flush()
    return run
