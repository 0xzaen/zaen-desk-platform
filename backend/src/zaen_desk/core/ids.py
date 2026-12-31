"""Prefixed ULIDs, adapted from Latent Research core/ids.py."""

from __future__ import annotations

import re
import secrets
import threading
import time
from enum import StrEnum

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ULID = "[0-7][0-9A-HJKMNP-TV-Z]{25}"


class IdPrefix(StrEnum):
    USER = "usr"
    SESSION = "ses"
    CONNECTION = "con"
    STRATEGY = "stg"
    VERSION = "ver"
    CHAT = "cht"
    MESSAGE = "msg"
    RUN = "run"
    AUTOMATION = "aut"
    ACCOUNT = "acc"
    ORDER = "ord"
    FILL = "fil"
    LEDGER = "led"
    AUDIT = "aud"
    APPROVAL = "apr"
    ALERT = "alr"


_lock = threading.Lock()
_last_ms = -1
_last_random = 0


def new_ulid() -> str:
    global _last_ms, _last_random
    with _lock:
        ms = time.time_ns() // 1_000_000
        if ms > _last_ms:
            _last_ms, _last_random = ms, secrets.randbits(80)
        else:
            _last_random += 1
            if _last_random >> 80:
                _last_ms, _last_random = _last_ms + 1, secrets.randbits(80)
        value = (_last_ms << 80) | _last_random
    return "".join(_CROCKFORD[(value >> shift) & 31] for shift in range(125, -1, -5))


def new_id(prefix: IdPrefix | str) -> str:
    return f"{IdPrefix(prefix)}_{new_ulid()}"


def is_id(value: str, prefix: IdPrefix | str | None = None) -> bool:
    prefixes = "|".join(IdPrefix) if prefix is None else str(IdPrefix(prefix))
    return re.fullmatch(f"(?:{prefixes})_{_ULID}", value) is not None
