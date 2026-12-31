"""Turn a plain-English idea into a validated StrategySpec.

Uses a hosted model when OPENAI_API_KEY or ANTHROPIC_API_KEY is set. Otherwise
a local parser drafts a spec from the idea so the product works without a key.
The user always confirms the spec in plain words before it is stored as checked.
"""

from __future__ import annotations

import json
import re

import httpx

from zaen_desk.config import get_settings
from zaen_desk.core.redaction import redact_strictly
from zaen_desk.strategies.spec import Condition, StrategySpec, plain_words, validate_spec

_TICKER = re.compile(r"\b([A-Z]{2,}[A-Z0-9-]{2,})\b")
_SLUG = re.compile(r"\b([a-z0-9]+(?:-[a-z0-9]+){2,})\b")
_PRICE = re.compile(r"(?:below|under|<=|at or below)\s*\$?(0?\.\d+|\d+(?:\.\d+)?)")
_PRICE_HI = re.compile(r"(?:above|over|>=|at or above)\s*\$?(0?\.\d+|\d+(?:\.\d+)?)")
_SIZE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:contracts?|shares?|lots?)\b", re.I)


def draft_from_text(idea: str) -> StrategySpec:
    text = idea.strip()
    lower = text.lower()
    venue = "kalshi"
    if "polymarket us" in lower or "polymarket.us" in lower:
        venue = "polymarket_us"
    elif "polymarket" in lower:
        venue = "polymarket"
    market = "KXTEST-YES"
    slug = _SLUG.search(text)
    ticker = _TICKER.search(text)
    if venue != "kalshi" and slug:
        market = slug.group(1)
    elif ticker:
        market = ticker.group(1)
    elif slug:
        market = slug.group(1)
    entry_price = "0.35"
    found = _PRICE.search(lower)
    if found:
        entry_price = _as_prob(found.group(1))
    exit_price = "0.55"
    found_hi = _PRICE_HI.search(lower)
    if found_hi:
        exit_price = _as_prob(found_hi.group(1))
    size = "10"
    found_size = _SIZE.search(text)
    if found_size:
        size = found_size.group(1)
    name = (text[:48] + "…") if len(text) > 48 else (text or "Untitled idea")
    return StrategySpec(
        name=name,
        venue=venue,  # type: ignore[arg-type]
        market=market,
        entry=Condition(kind="price_lte", value=entry_price),
        exit=Condition(kind="price_gte", value=exit_price),
        size=size,
        max_position=str(max(float(size) * 2, 20)),
    )


def _as_prob(raw: str) -> str:
    value = float(raw)
    if value > 1:
        value = value / 100
    return f"{value:.2f}"


async def draft_spec(idea: str) -> tuple[StrategySpec, str]:
    settings = get_settings()
    spec: StrategySpec | None = None
    if settings.openai_api_key:
        spec = await _openai_draft(idea, settings.openai_api_key)
    elif settings.anthropic_api_key:
        spec = await _anthropic_draft(idea, settings.anthropic_api_key)
    if spec is None:
        spec = draft_from_text(idea)
    spec = validate_spec(spec.model_dump())
    words = plain_words(spec)
    return spec, words


async def _openai_draft(idea: str, key: str) -> StrategySpec | None:
    prompt = _prompt(idea)
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json={
                    "model": "gpt-4o-mini",
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": prompt},
                        {"role": "user", "content": redact_strictly(idea)},
                    ],
                },
            )
        if response.status_code >= 400:
            return None
        content = response.json()["choices"][0]["message"]["content"]
        return validate_spec(json.loads(content))
    except Exception:
        return None


async def _anthropic_draft(idea: str, key: str) -> StrategySpec | None:
    prompt = _prompt(idea)
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json={
                    "model": "claude-3-5-haiku-latest",
                    "max_tokens": 800,
                    "messages": [{"role": "user", "content": prompt + "\n\n" + redact_strictly(idea)}],
                },
            )
        if response.status_code >= 400:
            return None
        text = response.json()["content"][0]["text"]
        start, end = text.find("{"), text.rfind("}")
        if start < 0:
            return None
        return validate_spec(json.loads(text[start : end + 1]))
    except Exception:
        return None


def _prompt(idea: str) -> str:
    _ = idea
    return (
        "You draft prediction-market strategy specs for Zaen Desk. "
        "Return JSON only with keys: name, venue (kalshi|polymarket_us|polymarket), "
        "market, entry {kind, value}, exit {kind, value}, order_type, size, max_position, "
        "caps {max_order_notional, max_position_notional, max_daily_loss, max_total_loss, "
        "max_open_orders, max_orders_per_minute}, schedule. "
        "kind is price_lte, price_gte, spread_lte, or always. Prices are probabilities 0-1. "
        "polymarket means international and is research only. Never include API keys."
    )
