"""Venue standing. Adapted from Latent Research core/venues.py.

Kalshi and Polymarket US may be traded (once live is enabled). Polymarket
international is research only: its geoblock docs list the US as close-only.
"""

from __future__ import annotations

from dataclasses import dataclass

from zaen_desk.core.enums import Venue, VenueStanding


@dataclass(frozen=True, slots=True)
class VenueInfo:
    venue: Venue
    name: str
    standing: VenueStanding
    why: str
    order_adapter: bool
    keys_accepted: bool


VENUES: dict[Venue, VenueInfo] = {
    Venue.KALSHI: VenueInfo(
        venue=Venue.KALSHI,
        name="Kalshi",
        standing=VenueStanding.LIVE,
        why="Kalshi is a CFTC-regulated US exchange. Users trade with their own API keys.",
        order_adapter=True,
        keys_accepted=True,
    ),
    Venue.POLYMARKET_US: VenueInfo(
        venue=Venue.POLYMARKET_US,
        name="Polymarket US",
        standing=VenueStanding.LIVE,
        why="Polymarket US is the US exchange. Users trade with their own API keys.",
        order_adapter=True,
        keys_accepted=True,
    ),
    Venue.POLYMARKET: VenueInfo(
        venue=Venue.POLYMARKET,
        name="Polymarket international",
        standing=VenueStanding.RESEARCH,
        why=(
            "Polymarket international lists the United States as close-only. "
            "Zaen Desk uses its public data for research and backtests only, "
            "and will not store a trading key for it."
        ),
        order_adapter=False,
        keys_accepted=False,
    ),
}


def standing_of(venue: Venue | str) -> VenueInfo:
    return VENUES[Venue(venue)]


def require_keys_allowed(venue: Venue | str) -> VenueInfo:
    info = standing_of(venue)
    if not info.keys_accepted:
        raise ValueError(info.why)
    return info


def require_live_venue(venue: Venue | str) -> VenueInfo:
    info = standing_of(venue)
    if info.standing is not VenueStanding.LIVE or not info.order_adapter:
        raise ValueError(info.why)
    return info
