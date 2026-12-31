"""Compile a StrategySpec to a latent_author-style Strategy class.

Adapted from Latent strategies/latent_author. MVP runs the spec interpreter
rather than executing user Python. The compiled source is stored so a version
is named by the hash of its text.
"""

from __future__ import annotations

import hashlib
import json

from zaen_desk.strategies.spec import StrategySpec, plain_words


def compile_spec(spec: StrategySpec) -> tuple[str, str, str]:
    source = _render(spec)
    digest = hashlib.sha256(source.encode()).hexdigest()
    return source, digest, plain_words(spec)


def spec_hash(spec: StrategySpec) -> str:
    payload = json.dumps(spec.model_dump(), sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def _render(spec: StrategySpec) -> str:
    return f'''"""Compiled from a Zaen Desk strategy spec. Do not edit by hand in the MVP."""

from zaen_desk.strategies.runtime import SpecStrategy

SPEC = {spec.model_dump()!r}


class Strategy(SpecStrategy):
    """Buy/sell Yes according to the confirmed spec."""

    def __init__(self, params=None):
        super().__init__(SPEC, params)
'''
