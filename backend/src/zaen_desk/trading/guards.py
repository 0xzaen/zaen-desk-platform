"""Plain-code guards. Adapted from Latent trading/guards.py."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from zaen_desk.config import get_settings
from zaen_desk.models import Automation, utcnow
from zaen_desk.trading.stop import stop_automation


async def run_guards(session: AsyncSession, user_id: str) -> list[str]:
    settings = get_settings()
    tripped: list[str] = []
    rows = await session.scalars(
        select(Automation).where(Automation.user_id == user_id, Automation.status == "running")
    )
    now = utcnow()
    for auto in rows:
        live = auto.stage == "live"
        limit = settings.live_stale_after_s if live else settings.paper_stale_after_s
        if auto.last_data_at is not None:
            from zaen_desk.models import as_utc

            age = (now - as_utc(auto.last_data_at)).total_seconds()
            if age > limit:
                await stop_automation(
                    session,
                    user_id=user_id,
                    automation=auto,
                    reason=f"stale data ({int(age)}s)",
                    flatten=auto.stop_policy == "halt_cancel_flatten",
                )
                tripped.append(auto.id)
    return tripped
