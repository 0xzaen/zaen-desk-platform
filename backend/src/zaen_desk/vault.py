"""Envelope-encrypted venue keys.

Each secret is sealed with its own data key (AES-256-GCM). The data key is
wrapped by the KMS. Ciphertext is bound to user_id, venue and connection id
as authenticated data, so a blob cannot be moved to another row.

Only the order worker calls decrypt. The web API stores, rotates, lists
fingerprints, and deletes. Plaintext is never logged.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from zaen_desk.core.enums import Venue
from zaen_desk.core.ids import IdPrefix, new_id
from zaen_desk.core.redaction import redact
from zaen_desk.core.venues import require_keys_allowed
from zaen_desk.kms import WrappedKey, get_kms
from zaen_desk.models import VenueConnection, utcnow


def _aad(user_id: str, venue: str, connection_id: str) -> bytes:
    return f"{user_id}|{venue}|{connection_id}".encode()


def fingerprint(material: str) -> str:
    digest = hashlib.sha256(material.encode()).hexdigest()
    tail = material.strip()[-4:] if len(material.strip()) >= 4 else "****"
    return f"{digest[:8]}…{tail}"


@dataclass(frozen=True, slots=True)
class SealedSecret:
    ciphertext: bytes
    nonce: bytes
    wrapped_dek: bytes
    wrap_nonce: bytes
    key_version: str


def seal(plaintext: str, *, user_id: str, venue: str, connection_id: str) -> SealedSecret:
    kms = get_kms()
    dek = os.urandom(32)
    nonce = os.urandom(12)
    ciphertext = AESGCM(dek).encrypt(nonce, plaintext.encode(), _aad(user_id, venue, connection_id))
    wrapped = kms.wrap(dek)
    return SealedSecret(ciphertext, nonce, wrapped.ciphertext, wrapped.nonce, wrapped.key_version)


def unseal(sealed: SealedSecret, *, user_id: str, venue: str, connection_id: str) -> str:
    kms = get_kms()
    dek = kms.unwrap(WrappedKey(sealed.wrapped_dek, sealed.wrap_nonce, sealed.key_version))
    plain = AESGCM(dek).decrypt(
        sealed.nonce, sealed.ciphertext, _aad(user_id, venue, connection_id)
    )
    return plain.decode()


def _sealed_from_row(row: VenueConnection, which: str) -> SealedSecret:
    if which == "primary":
        return SealedSecret(
            row.primary_ciphertext,
            row.primary_nonce,
            row.primary_wrapped_dek,
            row.primary_wrap_nonce,
            row.key_version,
        )
    return SealedSecret(
        row.secondary_ciphertext,
        row.secondary_nonce,
        row.secondary_wrapped_dek,
        row.secondary_wrap_nonce,
        row.key_version,
    )


async def store_connection(
    session: AsyncSession,
    *,
    user_id: str,
    venue: Venue | str,
    key_id: str,
    secret: str,
    label: str = "",
) -> VenueConnection:
    info = require_keys_allowed(venue)
    connection_id = new_id(IdPrefix.CONNECTION)
    primary = seal(key_id, user_id=user_id, venue=info.venue.value, connection_id=connection_id)
    secondary = seal(secret, user_id=user_id, venue=info.venue.value, connection_id=connection_id)
    row = VenueConnection(
        id=connection_id,
        user_id=user_id,
        venue=info.venue.value,
        label=label or info.name,
        key_id_fingerprint=fingerprint(key_id),
        secret_fingerprint=fingerprint(secret),
        key_version=primary.key_version,
        primary_ciphertext=primary.ciphertext,
        primary_nonce=primary.nonce,
        primary_wrapped_dek=primary.wrapped_dek,
        primary_wrap_nonce=primary.wrap_nonce,
        secondary_ciphertext=secondary.ciphertext,
        secondary_nonce=secondary.nonce,
        secondary_wrapped_dek=secondary.wrapped_dek,
        secondary_wrap_nonce=secondary.wrap_nonce,
        created_at=utcnow(),
        rotated_at=utcnow(),
    )
    session.add(row)
    await session.flush()
    return row


async def rotate_connection(
    session: AsyncSession,
    *,
    user_id: str,
    connection_id: str,
    key_id: str,
    secret: str,
) -> VenueConnection:
    row = await get_owned_connection(session, user_id, connection_id)
    primary = seal(key_id, user_id=user_id, venue=row.venue, connection_id=row.id)
    secondary = seal(secret, user_id=user_id, venue=row.venue, connection_id=row.id)
    row.key_id_fingerprint = fingerprint(key_id)
    row.secret_fingerprint = fingerprint(secret)
    row.key_version = primary.key_version
    row.primary_ciphertext = primary.ciphertext
    row.primary_nonce = primary.nonce
    row.primary_wrapped_dek = primary.wrapped_dek
    row.primary_wrap_nonce = primary.wrap_nonce
    row.secondary_ciphertext = secondary.ciphertext
    row.secondary_nonce = secondary.nonce
    row.secondary_wrapped_dek = secondary.wrapped_dek
    row.secondary_wrap_nonce = secondary.wrap_nonce
    row.rotated_at = utcnow()
    await session.flush()
    return row


async def delete_connection(session: AsyncSession, *, user_id: str, connection_id: str) -> None:
    row = await get_owned_connection(session, user_id, connection_id)
    await session.delete(row)
    await session.flush()


async def get_owned_connection(
    session: AsyncSession, user_id: str, connection_id: str
) -> VenueConnection:
    row = await session.get(VenueConnection, connection_id)
    if row is None or row.user_id != user_id:
        raise KeyError("connection not found")
    return row


async def list_connections(session: AsyncSession, user_id: str) -> list[VenueConnection]:
    result = await session.execute(
        select(VenueConnection).where(VenueConnection.user_id == user_id)
    )
    return list(result.scalars())


class DecryptDenied(RuntimeError):
    pass


async def decrypt_for_order_worker(
    session: AsyncSession,
    *,
    user_id: str,
    connection_id: str,
    caller: str,
    reason: str,
) -> tuple[str, str]:
    """The only decrypt path. `caller` must be the order worker."""
    if caller != "order_worker":
        raise DecryptDenied("only the order worker may decrypt venue keys")
    row = await get_owned_connection(session, user_id, connection_id)
    key_id = unseal(
        _sealed_from_row(row, "primary"),
        user_id=user_id,
        venue=row.venue,
        connection_id=row.id,
    )
    secret = unseal(
        _sealed_from_row(row, "secondary"),
        user_id=user_id,
        venue=row.venue,
        connection_id=row.id,
    )
    # Reason is audited by the caller; never include the secret.
    _ = redact(reason)
    return key_id, secret
