"""KMS-style envelope encryption.

LocalKms holds a master key in process memory (from KMS_MASTER_KEY, or ephemeral
in development). AwsKms wraps data keys with a customer-managed AWS KMS key.
The wrap/unwrap interface is the same.
"""

from __future__ import annotations

import base64
import os
from dataclasses import dataclass
from typing import Any, Protocol

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from zaen_desk.config import get_settings

_AWS_CONTEXT = {"purpose": "zaen-desk-envelope"}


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


class AwsKms:
    """Wraps data keys with AWS KMS Encrypt/Decrypt. The CMK never leaves KMS."""

    def __init__(self, key_id: str, client: Any | None = None) -> None:
        if not key_id:
            raise ValueError("KMS_KEY_ID is required for AwsKms")
        self._key_id = key_id
        self._client = client

    @property
    def key_version(self) -> str:
        return self._key_id

    def _kms(self) -> Any:
        if self._client is None:
            import boto3

            self._client = boto3.client("kms")
        return self._client

    def wrap(self, data_key: bytes) -> WrappedKey:
        response = self._kms().encrypt(
            KeyId=self._key_id,
            Plaintext=data_key,
            EncryptionContext=_AWS_CONTEXT,
        )
        return WrappedKey(response["CiphertextBlob"], b"", self._key_id)

    def unwrap(self, wrapped: WrappedKey) -> bytes:
        response = self._kms().decrypt(
            CiphertextBlob=wrapped.ciphertext,
            EncryptionContext=_AWS_CONTEXT,
            KeyId=self._key_id,
        )
        return response["Plaintext"]


_kms: Kms | None = None


def _master_bytes() -> bytes:
    raw = get_settings().kms_master_key.strip()
    if raw:
        key = base64.b64decode(raw)
        if len(key) != 32:
            raise ValueError("KMS_MASTER_KEY must decode to 32 bytes")
        return key
    env = os.environ.get("ZAEN_DEV_MASTER")
    if env:
        return base64.b64decode(env)
    generated = os.urandom(32)
    os.environ["ZAEN_DEV_MASTER"] = base64.b64encode(generated).decode()
    return generated


def get_kms() -> Kms:
    global _kms
    if _kms is None:
        settings = get_settings()
        if settings.kms_key_id.strip():
            _kms = AwsKms(settings.kms_key_id.strip())
        else:
            _kms = LocalKms(_master_bytes(), settings.kms_key_version)
    return _kms


def reset_kms() -> None:
    global _kms
    _kms = None
