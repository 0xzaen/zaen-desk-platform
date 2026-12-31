"""Always-on worker: collectors, paper steps, guards. Live sending is off unless flagged."""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select

from zaen_desk.config import get_settings
from zaen_desk.data.collectors import (
    collect_kalshi,
    collect_polymarket_international,
    collect_polymarket_us,
)
from zaen_desk.data.synthetic import synthetic_tape
from zaen_desk.db import SessionLocal, init_db
from zaen_desk.models import Automation, Quote, utcnow
from zaen_desk.paper import step_paper
from zaen_desk.trading.guards import run_guards

log = logging.getLogger("zaen.worker")


async def seed_synthetic_quotes(session) -> None:
    tape = synthetic_tape()
    last = tape[-1]
    row = await session.get(Quote, last.instrument)
    if row is None:
        session.add(
            Quote(
                instrument=last.instrument,
                venue="kalshi",
                bid=last.bid,
                ask=last.ask,
                last=last.last,
                title="Synthetic test market (not venue data)",
                updated_at=utcnow(),
            )
        )


async def loop() -> None:
    await init_db()
    settings = get_settings()
    while True:
        async with SessionLocal() as session:
            await seed_synthetic_quotes(session)
            try:
                await collect_kalshi(session)
            except Exception as error:
                log.info("kalshi collect skipped: %s", type(error).__name__)
            try:
                await collect_polymarket_us(session)
            except Exception as error:
                log.info("polymarket us collect skipped: %s", type(error).__name__)
            try:
                await collect_polymarket_international(session)
            except Exception as error:
                log.info("polymarket intl collect skipped: %s", type(error).__name__)
            autos = list(await session.scalars(select(Automation).where(Automation.status == "running")))
            users = {a.user_id for a in autos}
            for auto in autos:
                if auto.stage == "paper":
                    await step_paper(session, auto)
                elif auto.stage == "live" and not settings.live_trading_enabled:
                    auto.status = "halted"
                    auto.halt_reason = "live trading disabled"
            for user_id in users:
                await run_guards(session, user_id)
            await session.commit()
        await asyncio.sleep(15)


def run() -> None:
    logging.basicConfig(level=logging.INFO)
    asyncio.run(loop())


if __name__ == "__main__":
    run()
