from __future__ import annotations

import json
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from zaen_desk.core.ids import IdPrefix, new_id
from zaen_desk.core.redaction import redact_strictly
from zaen_desk.models import AuditEvent, utcnow


async def audit(
    session: AsyncSession,
    *,
    user_id: str,
    actor: str,
    action: str,
    reason: str = "",
    payload: dict[str, Any] | None = None,
) -> AuditEvent:
    safe_payload = json.loads(redact_strictly(json.dumps(payload or {}, default=str)))
    event = AuditEvent(
        id=new_id(IdPrefix.AUDIT),
        user_id=user_id,
        actor=actor,
        action=action,
        reason=redact_strictly(reason),
        payload_json=json.dumps(safe_payload),
        created_at=utcnow(),
    )
    session.add(event)
    await session.flush()
    return event
