"""Polymarket US order adapter, written from public docs (read 2026-12-31).

Auth: Ed25519 over timestamp_ms + method + path.
Headers: X-PM-Access-Key, X-PM-Timestamp, X-PM-Signature.
Trade host: https://api.polymarket.us
Public data: https://gateway.polymarket.us

Orders v2: POST /v2/orders  BID/ASK on the YES book.
Cancel: POST /v1/order/{orderId}/cancel with marketSlug.
Portfolio: GET /v1/portfolio/positions, GET /v1/account/balances.

There is no retail sandbox. Live placement is gated by LIVE_TRADING_ENABLED.
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from zaen_desk.venues.protocol import (
    VenueBusy,
    VenueOrder,
    VenueOrderRequest,
    VenueRejected,
    VenueState,
)

API = "https://api.polymarket.us"
GATEWAY = "https://gateway.polymarket.us"


def load_ed25519(secret: str) -> Ed25519PrivateKey:
    raw = secret.strip()
    try:
        decoded = base64.b64decode(raw)
        return Ed25519PrivateKey.from_private_bytes(decoded[:32])
    except Exception:
        pass
    if raw.startswith("-----BEGIN"):
        from cryptography.hazmat.primitives import serialization

        loaded = serialization.load_pem_private_key(raw.encode(), password=None)
        if isinstance(loaded, Ed25519PrivateKey):
            return loaded
    raise ValueError("Polymarket US secret must be a base64 Ed25519 key")


class PolymarketUSKeys:
    def __init__(self, key_id: str, secret: str) -> None:
        self._id = key_id
        self._private = load_ed25519(secret)

    def __repr__(self) -> str:
        return "PolymarketUSKeys(hidden)"

    def headers(self, method: str, path: str) -> dict[str, str]:
        timestamp = str(int(datetime.now(UTC).timestamp() * 1000))
        message = f"{timestamp}{method}{path}".encode()
        signature = base64.b64encode(self._private.sign(message)).decode()
        return {
            "X-PM-Access-Key": self._id,
            "X-PM-Timestamp": timestamp,
            "X-PM-Signature": signature,
            "Content-Type": "application/json",
        }


class PolymarketUSAdapter:
    venue = "polymarket_us"

    def __init__(
        self,
        key_id: str,
        secret: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._keys = PolymarketUSKeys(key_id, secret)
        self._http = httpx.AsyncClient(
            base_url=API, timeout=10.0, follow_redirects=False, trust_env=False, transport=transport
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _send(
        self,
        method: str,
        path: str,
        *,
        json: dict | None = None,
        idempotency: str | None = None,
    ) -> Any:
        headers = self._keys.headers(method, path)
        if idempotency:
            headers["Idempotency-Key"] = idempotency
        response = await self._http.request(method, path, headers=headers, json=json)
        if response.status_code == 429:
            raise VenueBusy("Polymarket US rate limit", wait_s=1.5)
        if response.status_code >= 400:
            raise VenueRejected(f"Polymarket US refused {method} {path} ({response.status_code})")
        if not response.content:
            return {}
        return response.json()

    async def check(self) -> VenueState:
        return await self.state()

    async def state(self) -> VenueState:
        balances = await self._send("GET", "/v1/account/balances")
        positions = await self._send("GET", "/v1/portfolio/positions")
        cash = Decimal("0")
        for row in balances.get("balances") or []:
            if str(row.get("currency", "USD")).upper() == "USD":
                cash = Decimal(str(row.get("currentBalance") or 0))
        held: dict[str, Decimal] = {}
        raw = positions.get("positions") or {}
        if isinstance(raw, dict):
            for slug, row in raw.items():
                qty = Decimal(str(row.get("netPositionDecimal") or row.get("netPosition") or 0))
                held[f"polymarket_us:{slug}"] = qty
        return VenueState(cash=cash, positions=held, may_trade=True)

    async def place(self, request: VenueOrderRequest) -> VenueOrder:
        slug = request.instrument.split(":", 1)[-1]
        tif = {
            "gtc": "TIME_IN_FORCE_GOOD_TILL_CANCEL",
            "day": "TIME_IN_FORCE_GOOD_TILL_DATE",
            "ioc": "TIME_IN_FORCE_IMMEDIATE_OR_CANCEL",
            "fok": "TIME_IN_FORCE_FILL_OR_KILL",
        }.get(request.tif, "TIME_IN_FORCE_GOOD_TILL_CANCEL")
        body = {
            "marketSlug": slug,
            "side": "BID" if request.side == "buy" else "ASK",
            "price": {"value": f"{request.price:.4f}", "currency": "USD"},
            "quantity": format(request.qty, "f"),
            "time_in_force": tif,
        }
        data = await self._send(
            "POST", "/v2/orders", json=body, idempotency=request.client_order_id
        )
        return VenueOrder(
            client_order_id=request.client_order_id,
            venue_order_id=str(data.get("id") or ""),
            instrument=request.instrument,
            side=request.side,
            state="working",
            remaining=request.qty,
        )

    async def cancel(self, venue_order_id: str, instrument: str) -> None:
        slug = instrument.split(":", 1)[-1]
        await self._send(
            "POST", f"/v1/order/{venue_order_id}/cancel", json={"marketSlug": slug}
        )
