"""Order-worker key use. The web API may ask the worker to check a key read-only."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from zaen_desk.audit import audit
from zaen_desk.config import get_settings
from zaen_desk.models import utcnow
from zaen_desk.vault import decrypt_for_order_worker, get_owned_connection
from zaen_desk.venues.kalshi import KalshiAdapter
from zaen_desk.venues.polymarket_us import PolymarketUSAdapter


async def adapter_for(session: AsyncSession, *, user_id: str, connection_id: str, reason: str):
    key_id, secret = await decrypt_for_order_worker(
        session,
        user_id=user_id,
        connection_id=connection_id,
        caller="order_worker",
        reason=reason,
    )
    row = await get_owned_connection(session, user_id, connection_id)
    await audit(
        session,
        user_id=user_id,
        actor="system:order-worker",
        action="key.decrypt",
        reason=reason,
        payload={"connection_id": connection_id, "venue": row.venue},
    )
    settings = get_settings()
    if row.venue == "kalshi":
        return KalshiAdapter(key_id, secret, demo=settings.kalshi_env == "demo"), row
    if row.venue == "polymarket_us":
        return PolymarketUSAdapter(key_id, secret), row
    raise ValueError("no order adapter for this venue")


async def check_connection_readonly(
    session: AsyncSession, *, user_id: str, connection_id: str
) -> dict:
    """Read-only venue check. Decrypt happens as the order worker, never in the API process
    in production; in this MVP the API process hosts the worker helper but still goes through
    decrypt_for_order_worker."""
    adapter, row = await adapter_for(
        session, user_id=user_id, connection_id=connection_id, reason="read-only key check"
    )
    try:
        state = await adapter.check()
        row.last_check_ok = True
        row.last_check_at = utcnow()
        return {"ok": True, "cash": str(state.cash), "positions": {k: str(v) for k, v in state.positions.items()}}
    except Exception as error:
        row.last_check_ok = False
        row.last_check_at = utcnow()
        return {"ok": False, "error": type(error).__name__}
    finally:
        await adapter.aclose()
        # Drop plaintext references.
        del adapter
