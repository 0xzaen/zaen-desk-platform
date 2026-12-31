import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

from zaen_desk.auth import create_user
from zaen_desk.core.redaction import redact, strip_auth_headers
from zaen_desk.vault import (
    DecryptDenied,
    decrypt_for_order_worker,
    seal,
    store_connection,
    unseal,
)


def _pem() -> str:
    key = Ed25519PrivateKey.generate()
    return key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()


async def test_envelope_roundtrip_and_aad_binding(session):
    user = await create_user(session, email="vault@example.com", password="password123")
    row = await store_connection(
        session, user_id=user.id, venue="kalshi", key_id="kid-12345678", secret=_pem()
    )
    key_id, secret = await decrypt_for_order_worker(
        session,
        user_id=user.id,
        connection_id=row.id,
        caller="order_worker",
        reason="test",
    )
    assert key_id == "kid-12345678"
    assert "BEGIN PRIVATE KEY" in secret
    sealed = seal("hello", user_id=user.id, venue="kalshi", connection_id=row.id)
    with pytest.raises(Exception):  # noqa: B017 — AES-GCM fails closed on AAD mismatch
        unseal(sealed, user_id="usr_other", venue="kalshi", connection_id=row.id)


async def test_only_order_worker_decrypts(session):
    user = await create_user(session, email="vault2@example.com", password="password123")
    row = await store_connection(
        session, user_id=user.id, venue="polymarket_us", key_id="kid", secret="c2VjcmV0"
    )
    with pytest.raises(DecryptDenied):
        await decrypt_for_order_worker(
            session, user_id=user.id, connection_id=row.id, caller="web_api", reason="no"
        )


def test_redaction_covers_venue_secrets():
    pem = "-----BEGIN PRIVATE KEY-----\nABC123\n-----END PRIVATE KEY-----"
    assert "ABC123" not in redact(pem)
    text = "KALSHI-ACCESS-SIGNATURE: dGVzdHNpZw=="
    assert "dGVzdHNpZw" not in redact(text)
    headers = strip_auth_headers(
        {"X-PM-Signature": "abc", "X-PM-Access-Key": "kid", "Accept": "application/json"}
    )
    assert headers["X-PM-Signature"] == "[hidden]"
    assert headers["Accept"] == "application/json"


async def test_polymarket_international_keys_refused(client):
    from conftest import auth, signup

    token = await signup(client, "intl@example.com")
    response = await client.post(
        "/v1/connections",
        headers=auth(token),
        json={"venue": "polymarket", "key_id": "x", "secret": "y"},
    )
    assert response.status_code == 400
