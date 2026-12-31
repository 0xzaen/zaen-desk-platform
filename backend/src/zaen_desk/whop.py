"""Whop membership hook.

When WHOP_API_KEY and WHOP_PRODUCT_ID are unset, every signed-up user is allowed
(local MVP). When they are set, sign-up and login call Whop and refuse users
without an active membership of that product.

Wire-up later:
  1. Set WHOP_API_KEY and WHOP_PRODUCT_ID.
  2. Optionally store user.whop_user_id after OAuth.
  3. membership_allows() is the single gate used by auth.create_user and login.
"""

from __future__ import annotations

import httpx

from zaen_desk.config import get_settings


async def membership_allows(*, email: str, whop_user_id: str | None) -> tuple[bool, str]:
    settings = get_settings()
    if not settings.whop_api_key or not settings.whop_product_id:
        return True, "whop membership check is not configured"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            # Hook: replace with the current Whop memberships endpoint when going live.
            response = await client.get(
                "https://api.whop.com/api/v5/company/memberships",
                headers={"Authorization": f"Bearer {settings.whop_api_key}"},
                params={"product_id": settings.whop_product_id, "email": email},
            )
        if response.status_code >= 400:
            return False, "could not verify Whop membership"
        data = response.json()
        rows = data.get("data") or data.get("memberships") or []
        for row in rows:
            status = str(row.get("status", "")).lower()
            if status in {"active", "trialing", "completed"}:
                return True, "active membership"
        if whop_user_id:
            return False, "no active Whop membership for this account"
        return False, "Zaen Desk is for members with an active Whop subscription"
    except httpx.HTTPError:
        return False, "could not reach Whop to verify membership"
