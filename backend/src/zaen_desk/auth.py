from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from zaen_desk.config import get_settings
from zaen_desk.core.ids import IdPrefix, new_id
from zaen_desk.db import get_session
from zaen_desk.models import AuthSession, User, as_utc, utcnow
from zaen_desk.whop import membership_allows

PBKDF_ROUNDS = 210_000


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF_ROUNDS)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, digest_hex = stored.split("$", 1)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), PBKDF_ROUNDS)
    return hmac.compare_digest(digest.hex(), digest_hex)


def hash_token(token: str) -> str:
    secret = get_settings().session_secret.encode()
    return hmac.new(secret, token.encode(), hashlib.sha256).hexdigest()


async def create_user(
    session: AsyncSession, *, email: str, password: str, display_name: str = ""
) -> User:
    email = email.strip().lower()
    existing = await session.scalar(select(User).where(User.email == email))
    if existing:
        raise ValueError("an account with that email already exists")
    allowed, reason = await membership_allows(email=email, whop_user_id=None)
    if not allowed:
        raise PermissionError(reason)
    user = User(
        id=new_id(IdPrefix.USER),
        email=email,
        password_hash=hash_password(password),
        display_name=display_name or email.split("@")[0],
        membership_ok=True,
        created_at=utcnow(),
    )
    session.add(user)
    await session.flush()
    return user


async def login(session: AsyncSession, *, email: str, password: str) -> tuple[User, str]:
    user = await session.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None or not verify_password(password, user.password_hash):
        raise ValueError("email or password is wrong")
    allowed, reason = await membership_allows(email=user.email, whop_user_id=user.whop_user_id)
    if not allowed:
        raise PermissionError(reason)
    token = secrets.token_urlsafe(32)
    session.add(
        AuthSession(
            id=new_id(IdPrefix.SESSION),
            user_id=user.id,
            token_hash=hash_token(token),
            created_at=utcnow(),
            expires_at=utcnow() + timedelta(days=14),
        )
    )
    await session.flush()
    return user, token


async def user_from_token(session: AsyncSession, token: str) -> User | None:
    row = await session.scalar(select(AuthSession).where(AuthSession.token_hash == hash_token(token)))
    if row is None or as_utc(row.expires_at) < utcnow():
        return None
    return await session.get(User, row.user_id)


async def current_user(
    request: Request, session: AsyncSession = Depends(get_session)
) -> User:
    header = request.headers.get("authorization", "")
    token = ""
    if header.lower().startswith("bearer "):
        token = header[7:].strip()
    if not token:
        token = request.cookies.get("zaen_session", "")
    if not token:
        raise HTTPException(401, "sign in required")
    user = await user_from_token(session, token)
    if user is None:
        raise HTTPException(401, "session expired")
    return user
