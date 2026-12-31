"""KMS-style envelope encryption.

LocalKms holds a master key in process memory (from KMS_MASTER_KEY, or ephemeral
in development). Production should replace this with a cloud KMS; the interface
stays the same.
"""

from __future__ import annotations

import base64
import os
from dataclasses import dataclass
from typing import Protocol

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from zaen_desk.config import get_settings


@dataclass(frozen=True, slots=True)
class WrappedKey:
    ciphertext: bytes
    nonce: bytes
    key_version: str


class Kms(Protocol):
    def wrap(self, data_key: bytes) -> WrappedKey: ...
    def unwrap(self, wrapped: WrappedKey) -> bytes: ...
    @property
    def key_version(self) -> str: ...


class LocalKms:
    def __init__(self, master_key: bytes, key_version: str = "v1") -> None:
        if len(master_key) != 32:
            raise ValueError("master key must be 32 bytes")
        self._aes = AESGCM(master_key)
        self._version = key_version

    @property
    def key_version(self) -> str:
        return self._version

    def wrap(self, data_key: bytes) -> WrappedKey:
        nonce = os.urandom(12)
        return WrappedKey(self._aes.encrypt(nonce, data_key, b"zaen-kms-wrap"), nonce, self._version)

    def unwrap(self, wrapped: WrappedKey) -> bytes:
        if wrapped.key_version != self._version:
            raise ValueError(f"unknown key version {wrapped.key_version}")
        return self._aes.decrypt(wrapped.nonce, wrapped.ciphertext, b"zaen-kms-wrap")


_kms: LocalKms | None = None


def _master_bytes() -> bytes:
    raw = get_settings().kms_master_key.strip()
    if raw:
        key = base64.b64decode(raw)
        if len(key) != 32:
            raise ValueError("KMS_MASTER_KEY must decode to 32 bytes")
        return key
    # Dev fallback: stable for the process so restarts of tests with a fixed env work.
    env = os.environ.get("ZAEN_DEV_MASTER")
    if env:
        return base64.b64decode(env)
    generated = os.urandom(32)
    os.environ["ZAEN_DEV_MASTER"] = base64.b64encode(generated).decode()
    return generated


def get_kms() -> LocalKms:
    global _kms
    if _kms is None:
        settings = get_settings()
        _kms = LocalKms(_master_bytes(), settings.kms_key_version)
    return _kms


def reset_kms() -> None:
    global _kms
    _kms = None
