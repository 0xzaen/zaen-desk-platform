"""Declarative strategy spec for prediction markets.

The agent fills this schema. It is validated, shown back in plain words, and
compiled to a latent_author-style Strategy class. Users confirm before a version
is stored as checked.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from zaen_desk.core.enums import Venue
from zaen_desk.core.money import parse_decimal
from zaen_desk.core.venues import standing_of


class Condition(BaseModel):
    kind: Literal["price_lte", "price_gte", "spread_lte", "always"]
    value: str | None = None

    @field_validator("value")
    @classmethod
    def _decimal_or_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parse_decimal(value)
        return value


class CapsSpec(BaseModel):
    max_order_notional: str = "25"
    max_position_notional: str = "100"
    max_daily_loss: str = "50"
    max_total_loss: str = "100"
    max_open_orders: int = 5
    max_orders_per_minute: int = 10


class StrategySpec(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    venue: Literal["kalshi", "polymarket_us", "polymarket"]
    market: str = Field(min_length=1, max_length=160)
    entry: Condition
    exit: Condition
    order_type: Literal["limit", "market"] = "limit"
    size: str = "10"
    max_position: str = "20"
    caps: CapsSpec = Field(default_factory=CapsSpec)
    schedule: Literal["every_quote", "every_minute"] = "every_quote"

    @field_validator("size", "max_position")
    @classmethod
    def _positive(cls, value: str) -> str:
        if parse_decimal(value) <= 0:
            raise ValueError("must be positive")
        return value

    @field_validator("venue")
    @classmethod
    def _known(cls, value: str) -> str:
        standing_of(value)
        return value

    @property
    def instrument(self) -> str:
        if ":" in self.market:
            return self.market
        return f"{self.venue}:{self.market}"

    def size_dec(self) -> Decimal:
        return parse_decimal(self.size)


def validate_spec(data: dict) -> StrategySpec:
    return StrategySpec.model_validate(data)


def plain_words(spec: StrategySpec) -> str:
    venue = standing_of(spec.venue).name
    research = ""
    if spec.venue == Venue.POLYMARKET:
        research = " This venue is research and backtests only; it cannot go live."
    entry = _condition_words("Enter", spec.entry)
    exit_ = _condition_words("Exit", spec.exit)
    return (
        f"{spec.name}: on {venue}, market {spec.market}. {entry} {exit_} "
        f"Order size {spec.size} contracts, max position {spec.max_position}. "
        f"Caps: ${spec.caps.max_order_notional} per order, "
        f"${spec.caps.max_position_notional} position, "
        f"${spec.caps.max_daily_loss} daily loss stop.{research}"
    )


def _condition_words(verb: str, condition: Condition) -> str:
    if condition.kind == "always":
        return f"{verb} on every tick."
    if condition.kind == "price_lte":
        return f"{verb} when the Yes price is at or below {condition.value}."
    if condition.kind == "price_gte":
        return f"{verb} when the Yes price is at or above {condition.value}."
    if condition.kind == "spread_lte":
        return f"{verb} when the spread is at or below {condition.value}."
    return f"{verb}."
