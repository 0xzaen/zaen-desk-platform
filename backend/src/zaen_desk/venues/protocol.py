"""Venue adapter protocol, adapted from Latent trading/adapters.py protocol 2."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol


class VenueRejected(Exception):
    pass


class VenueBusy(VenueRejected):
    def __init__(self, message: str, *, wait_s: float) -> None:
        super().__init__(message)
        self.wait_s = wait_s


@dataclass(frozen=True, slots=True)
class VenueOrderRequest:
    client_order_id: str
    instrument: str
    side: str
    qty: Decimal
    price: Decimal
    tif: str = "gtc"
    reduce_only: bool = False


@dataclass(frozen=True, slots=True)
class VenueOrder:
    client_order_id: str | None
    venue_order_id: str
    instrument: str
    side: str
    state: str
    remaining: Decimal


@dataclass(frozen=True, slots=True)
class VenueState:
    cash: Decimal
    positions: dict[str, Decimal]
    may_trade: bool = True


class VenueAdapter(Protocol):
    venue: str

    async def check(self) -> VenueState: ...
    async def place(self, request: VenueOrderRequest) -> VenueOrder: ...
    async def cancel(self, venue_order_id: str, instrument: str) -> None: ...
    async def state(self) -> VenueState: ...
    async def aclose(self) -> None: ...
