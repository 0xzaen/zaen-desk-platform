"""In-memory venue for tests. Never talks to a real exchange."""

from __future__ import annotations

from decimal import Decimal

from zaen_desk.venues.protocol import VenueOrder, VenueOrderRequest, VenueRejected, VenueState


class FakeVenue:
    def __init__(self, venue: str = "kalshi") -> None:
        self.venue = venue
        self.cash = Decimal("1000")
        self.positions: dict[str, Decimal] = {}
        self.orders: dict[str, VenueOrder] = {}
        self.placed: list[VenueOrderRequest] = []

    async def aclose(self) -> None:
        return None

    async def check(self) -> VenueState:
        return await self.state()

    async def state(self) -> VenueState:
        return VenueState(cash=self.cash, positions=dict(self.positions), may_trade=True)

    async def place(self, request: VenueOrderRequest) -> VenueOrder:
        self.placed.append(request)
        order = VenueOrder(
            client_order_id=request.client_order_id,
            venue_order_id=f"fake-{len(self.placed)}",
            instrument=request.instrument,
            side=request.side,
            state="working",
            remaining=request.qty,
        )
        self.orders[order.venue_order_id] = order
        return order

    async def cancel(self, venue_order_id: str, instrument: str) -> None:
        if venue_order_id not in self.orders:
            raise VenueRejected("unknown order")
        self.orders.pop(venue_order_id)
