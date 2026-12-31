"""Kalshi production (and demo) adapter with per-user keys.

Signing adapted from Latent venues/kalshi/keys.py:
timestamp_ms + method + path, Ed25519 or RSA-PSS.

Production hosts (docs.kalshi.com, read 2026-12-31):
  GET  https://external-api-read.kalshi.com/trade-api/v2
  POST https://external-api.kalshi.com/trade-api/v2
Demo:
  GET  https://external-api-read.demo.kalshi.co/trade-api/v2
  POST https://external-api.demo.kalshi.co/trade-api/v2
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import urlparse

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.padding import MGF1, PSS
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey

from zaen_desk.venues.protocol import (
    VenueBusy,
    VenueOrder,
    VenueOrderRequest,
    VenueRejected,
    VenueState,
)

PROD_READ = "https://external-api-read.kalshi.com/trade-api/v2"
PROD_TRADE = "https://external-api.kalshi.com/trade-api/v2"
DEMO_READ = "https://external-api-read.demo.kalshi.co/trade-api/v2"
DEMO_TRADE = "https://external-api.demo.kalshi.co/trade-api/v2"
PREFIX = "/trade-api/v2"


class KalshiKeys:
    def __init__(self, key_id: str, private_pem: str) -> None:
        self._id = key_id
        loaded = serialization.load_pem_private_key(private_pem.encode(), password=None)
        if not isinstance(loaded, Ed25519PrivateKey | RSAPrivateKey):
            raise ValueError("Kalshi private key must be Ed25519 or RSA PEM")
        self._private = loaded

    def __repr__(self) -> str:
        return "KalshiKeys(hidden)"

    def headers(self, method: str, path: str) -> dict[str, str]:
        at = str(int(datetime.now(UTC).timestamp() * 1000))
        message = f"{at}{method}{path.partition('?')[0]}".encode()
        if isinstance(self._private, Ed25519PrivateKey):
            signature = self._private.sign(message)
        else:
            padding = PSS(mgf=MGF1(hashes.SHA256()), salt_length=PSS.DIGEST_LENGTH)
            signature = self._private.sign(message, padding, hashes.SHA256())
        return {
            "KALSHI-ACCESS-KEY": self._id,
            "KALSHI-ACCESS-TIMESTAMP": at,
            "KALSHI-ACCESS-SIGNATURE": base64.b64encode(signature).decode("ascii"),
        }


class KalshiAdapter:
    venue = "kalshi"

    def __init__(
        self,
        key_id: str,
        private_pem: str,
        *,
        demo: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._keys = KalshiKeys(key_id, private_pem)
        self._read = DEMO_READ if demo else PROD_READ
        self._trade = DEMO_TRADE if demo else PROD_TRADE
        self._http = httpx.AsyncClient(
            timeout=10.0, follow_redirects=False, trust_env=False, transport=transport
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _send(
        self, method: str, path: str, *, trade: bool = False, json: dict | None = None
    ) -> Any:
        base = self._trade if trade or method != "GET" else self._read
        url = f"{base}{path}"
        sign_path = PREFIX + path.split("?")[0]
        headers = self._keys.headers(method, sign_path)
        response = await self._http.request(method, url, headers=headers, json=json)
        if response.status_code == 429:
            raise VenueBusy("Kalshi rate limit", wait_s=1.0)
        if response.status_code >= 400:
            raise VenueRejected(f"Kalshi refused {method} {path} ({response.status_code})")
        if not response.content:
            return {}
        return response.json()

    async def check(self) -> VenueState:
        return await self.state()

    async def state(self) -> VenueState:
        balance = await self._send("GET", "/portfolio/balance")
        positions = await self._send("GET", "/portfolio/positions")
        cash_cents = Decimal(str(balance.get("balance", 0)))
        cash = cash_cents / Decimal("100") if cash_cents > 1000 else cash_cents
        # Kalshi documents balance in cents.
        if "balance" in balance:
            cash = Decimal(str(balance["balance"])) / Decimal("100")
        held: dict[str, Decimal] = {}
        for row in positions.get("market_positions") or []:
            ticker = row.get("ticker")
            qty = Decimal(str(row.get("position_fp") or row.get("position") or 0))
            if ticker:
                held[f"kalshi:{ticker}"] = qty
        return VenueState(cash=cash, positions=held, may_trade=True)

    async def place(self, request: VenueOrderRequest) -> VenueOrder:
        ticker = request.instrument.split(":", 1)[-1]
        body = {
            "ticker": ticker,
            "client_order_id": request.client_order_id,
            "side": "bid" if request.side == "buy" else "ask",
            "count": f"{request.qty:.2f}",
            "price": f"{request.price:.4f}",
            "time_in_force": {
                "gtc": "good_till_canceled",
                "day": "good_till_canceled",
                "ioc": "immediate_or_cancel",
                "fok": "fill_or_kill",
            }.get(request.tif, "good_till_canceled"),
            "self_trade_prevention_type": "taker_at_cross",
        }
        if request.reduce_only and request.tif == "ioc":
            body["reduce_only"] = True
        data = await self._send("POST", "/portfolio/events/orders", trade=True, json=body)
        order = data.get("order") or data
        return VenueOrder(
            client_order_id=request.client_order_id,
            venue_order_id=str(order.get("order_id") or order.get("id") or ""),
            instrument=request.instrument,
            side=request.side,
            state=str(order.get("status") or "working"),
            remaining=request.qty,
        )

    async def cancel(self, venue_order_id: str, instrument: str) -> None:
        await self._send("DELETE", f"/portfolio/events/orders/{venue_order_id}", trade=True)


def public_markets_url(demo: bool = False) -> str:
    return (DEMO_READ if demo else PROD_READ) + "/markets"


# silence unused import if urlparse kept for future host checks
_ = urlparse
