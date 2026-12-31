"""Secret redaction, adapted from Latent Research core/redaction.py.

Extended for Kalshi PEM blocks, Polymarket US secrets, and venue signing headers.
Never log keys. Call `redact` on anything shown or stored.
"""

from __future__ import annotations

import re
from typing import Any

HIDDEN = "[hidden]"

_PEM = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
    re.DOTALL,
)
_PEM_OPEN = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*", re.DOTALL)

# Venue auth headers, whatever the value looks like.
_HEADERS = re.compile(
    r"(?i)("
    r"kalshi-access-key|kalshi-access-signature|kalshi-access-timestamp|"
    r"x-pm-access-key|x-pm-signature|x-pm-timestamp|"
    r"authorization|idempotency-key"
    r")\s*[:=]\s*\S+"
)

_NAMED = re.compile(
    r"(?i)(private[_-]?key|secret[_-]?key|api[_-]?secret|api[_-]?key|"
    r"polymarket[_-]?secret|kalshi[_-]?private)\s*[:=]\s*\S+"
)

# Ed25519 secret as raw base64 (32 or 64 bytes).
_B64_SECRET = re.compile(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{43,88}={0,2}(?![A-Za-z0-9+/=])")

_AUTH_HEADER_NAMES = frozenset(
    {
        "authorization",
        "kalshi-access-key",
        "kalshi-access-signature",
        "kalshi-access-timestamp",
        "x-pm-access-key",
        "x-pm-signature",
        "x-pm-timestamp",
        "idempotency-key",
    }
)


def redact(text: str) -> str:
    if not text:
        return text
    text = _PEM.sub(HIDDEN, text)
    text = _PEM_OPEN.sub(HIDDEN, text)
    text = _HEADERS.sub(lambda m: f"{m.group(1)}: {HIDDEN}", text)
    text = _NAMED.sub(lambda m: f"{m.group(1)}={HIDDEN}", text)
    return text


def redact_strictly(text: str) -> str:
    text = redact(text)
    return _B64_SECRET.sub(HIDDEN, text)


def strip_auth_headers(headers: dict[str, Any] | None) -> dict[str, Any]:
    if not headers:
        return {}
    out: dict[str, Any] = {}
    for key, value in headers.items():
        if str(key).lower() in _AUTH_HEADER_NAMES:
            out[key] = HIDDEN
        else:
            out[key] = redact(str(value)) if isinstance(value, str) else value
    return out


def has_secret(text: str) -> bool:
    return redact(text) != text
