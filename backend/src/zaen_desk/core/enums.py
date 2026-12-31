"""Closed vocabularies, adapted from Latent Research core/enums.py."""

from enum import StrEnum


class Stage(StrEnum):
    BACKTEST = "backtest"
    PAPER = "paper"
    LIVE = "live"


class Venue(StrEnum):
    KALSHI = "kalshi"
    POLYMARKET_US = "polymarket_us"
    POLYMARKET = "polymarket"
    """International. Data and backtests only."""


class VenueStanding(StrEnum):
    LIVE = "live"
    RESEARCH = "research"


class OrderSide(StrEnum):
    BUY = "buy"
    SELL = "sell"


class OrderType(StrEnum):
    LIMIT = "limit"
    MARKET = "market"


class TimeInForce(StrEnum):
    GTC = "gtc"
    IOC = "ioc"
    FOK = "fok"
    DAY = "day"


class OrderState(StrEnum):
    ACCEPTED = "accepted"
    WORKING = "working"
    PARTIALLY_FILLED = "partially_filled"
    FILLED = "filled"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    REJECTED = "rejected"


class VersionState(StrEnum):
    DRAFT = "draft"
    CHECKED = "checked"
    APPROVED = "approved"
    FAILED = "failed"


class AutomationStatus(StrEnum):
    RUNNING = "running"
    STOPPED = "stopped"
    HALTED = "halted"


class StopPolicy(StrEnum):
    HALT_CANCEL = "halt_cancel"
    HALT_CANCEL_FLATTEN = "halt_cancel_flatten"
