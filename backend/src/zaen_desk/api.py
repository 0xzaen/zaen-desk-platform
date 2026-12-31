from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from zaen_desk.agent import draft_spec
from zaen_desk.audit import audit
from zaen_desk.auth import create_user, current_user, login
from zaen_desk.backtest import run_backtest
from zaen_desk.config import get_settings
from zaen_desk.core.ids import IdPrefix, new_id
from zaen_desk.core.venues import VENUES, require_keys_allowed
from zaen_desk.db import get_session
from zaen_desk.live import LiveBlocked, approve_version, promote_to_live
from zaen_desk.models import (
    Account,
    AuditEvent,
    Automation,
    ChatMessage,
    ChatThread,
    Fill,
    Order,
    Position,
    Quote,
    Reconciliation,
    Run,
    Strategy,
    StrategyVersion,
    User,
    utcnow,
)
from zaen_desk.paper import start_paper
from zaen_desk.strategies.compiler import compile_spec
from zaen_desk.trading.recon import reconcile_account
from zaen_desk.trading.stop import set_kill_switch, stop_automation
from zaen_desk.vault import (
    delete_connection,
    list_connections,
    rotate_connection,
    store_connection,
)
from zaen_desk.worker_keys import check_connection_readonly

router = APIRouter()


class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)
    display_name: str = ""


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class KeyIn(BaseModel):
    venue: str
    key_id: str
    secret: str
    label: str = ""


class IdeaIn(BaseModel):
    idea: str
    thread_id: str | None = None


class ConfirmIn(BaseModel):
    version_id: str


class KillIn(BaseModel):
    engaged: bool
    reason: str = ""


def owned(row: Any, user: User, what: str = "not found"):
    if row is None or getattr(row, "user_id", None) != user.id:
        raise HTTPException(404, what)
    return row


@router.get("/health")
async def health():
    settings = get_settings()
    return {
        "ok": True,
        "live_trading_enabled": settings.live_trading_enabled,
        "whop_gated": bool(settings.whop_api_key and settings.whop_product_id),
    }


@router.post("/auth/signup")
async def signup(body: SignupIn, session: AsyncSession = Depends(get_session)):
    try:
        user = await create_user(
            session, email=body.email, password=body.password, display_name=body.display_name
        )
        await session.commit()
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    except PermissionError as error:
        raise HTTPException(403, str(error)) from error
    user, token = await login(session, email=body.email, password=body.password)
    await session.commit()
    return {"token": token, "user": _user(user)}


@router.post("/auth/login")
async def login_route(body: LoginIn, session: AsyncSession = Depends(get_session)):
    try:
        user, token = await login(session, email=body.email, password=body.password)
        await session.commit()
    except ValueError as error:
        raise HTTPException(401, str(error)) from error
    except PermissionError as error:
        raise HTTPException(403, str(error)) from error
    return {"token": token, "user": _user(user)}


@router.get("/me")
async def me(user: User = Depends(current_user)):
    return _user(user)


@router.get("/venues")
async def venues():
    return [
        {
            "venue": info.venue.value,
            "name": info.name,
            "standing": info.standing.value,
            "why": info.why,
            "order_adapter": info.order_adapter,
            "keys_accepted": info.keys_accepted,
        }
        for info in VENUES.values()
    ]


@router.get("/connections")
async def connections(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rows = await list_connections(session, user.id)
    return [_connection(row) for row in rows]


@router.post("/connections")
async def add_connection(
    body: KeyIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    try:
        require_keys_allowed(body.venue)
        row = await store_connection(
            session,
            user_id=user.id,
            venue=body.venue,
            key_id=body.key_id,
            secret=body.secret,
            label=body.label,
        )
        await audit(
            session,
            user_id=user.id,
            actor=f"user:{user.id}",
            action="key.store",
            reason="user added a venue key",
            payload={"connection_id": row.id, "venue": row.venue},
        )
        await session.commit()
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    return _connection(row)


@router.post("/connections/{connection_id}/rotate")
async def rotate(
    connection_id: str,
    body: KeyIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        row = await rotate_connection(
            session, user_id=user.id, connection_id=connection_id, key_id=body.key_id, secret=body.secret
        )
        await audit(
            session,
            user_id=user.id,
            actor=f"user:{user.id}",
            action="key.rotate",
            reason="user rotated a venue key",
            payload={"connection_id": row.id},
        )
        await session.commit()
    except KeyError:
        raise HTTPException(404, "connection not found") from None
    return _connection(row)


@router.delete("/connections/{connection_id}")
async def remove_connection(
    connection_id: str,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        await delete_connection(session, user_id=user.id, connection_id=connection_id)
        autos = await session.scalars(
            select(Automation).where(
                Automation.user_id == user.id, Automation.stage == "live", Automation.status == "running"
            )
        )
        for auto in autos:
            account = await session.get(Account, auto.account_id)
            if account and account.connection_id == connection_id:
                await stop_automation(
                    session, user_id=user.id, automation=auto, reason="venue key deleted"
                )
        await audit(
            session,
            user_id=user.id,
            actor=f"user:{user.id}",
            action="key.delete",
            reason="user deleted a venue key",
            payload={"connection_id": connection_id},
        )
        await session.commit()
    except KeyError:
        raise HTTPException(404, "connection not found") from None
    return {"ok": True}


@router.post("/connections/{connection_id}/check")
async def check_connection(
    connection_id: str,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        result = await check_connection_readonly(session, user_id=user.id, connection_id=connection_id)
        await session.commit()
        return result
    except KeyError:
        raise HTTPException(404, "connection not found") from None


@router.post("/agent/draft")
async def agent_draft(
    body: IdeaIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    thread_id = body.thread_id
    if thread_id:
        thread = owned(await session.get(ChatThread, thread_id), user)
    else:
        thread = ChatThread(id=new_id(IdPrefix.CHAT), user_id=user.id, created_at=utcnow())
        session.add(thread)
        await session.flush()
        thread_id = thread.id
    session.add(
        ChatMessage(
            id=new_id(IdPrefix.MESSAGE),
            user_id=user.id,
            thread_id=thread_id,
            role="user",
            content=body.idea,
            created_at=utcnow(),
        )
    )
    spec, words = await draft_spec(body.idea)
    strategy = Strategy(
        id=new_id(IdPrefix.STRATEGY),
        user_id=user.id,
        name=spec.name,
        idea=body.idea,
        created_at=utcnow(),
    )
    session.add(strategy)
    source, digest, words = compile_spec(spec)
    version = StrategyVersion(
        id=new_id(IdPrefix.VERSION),
        user_id=user.id,
        strategy_id=strategy.id,
        content_hash=digest,
        spec_json=spec.model_dump_json(),
        compiled_python=source,
        plain_words=words,
        state="draft",
        confirmed=False,
        created_at=utcnow(),
    )
    session.add(version)
    session.add(
        ChatMessage(
            id=new_id(IdPrefix.MESSAGE),
            user_id=user.id,
            thread_id=thread_id,
            role="assistant",
            content=words + " Confirm this spec to continue.",
            spec_json=spec.model_dump_json(),
            version_id=version.id,
            created_at=utcnow(),
        )
    )
    await audit(
        session,
        user_id=user.id,
        actor="agent:desk",
        action="strategy.draft",
        reason="drafted a spec from the user's idea",
        payload={"strategy_id": strategy.id, "version_id": version.id},
    )
    await session.commit()
    return {
        "thread_id": thread_id,
        "strategy_id": strategy.id,
        "version_id": version.id,
        "spec": spec.model_dump(),
        "plain_words": words,
        "needs_confirmation": True,
    }


@router.post("/strategies/confirm")
async def confirm(
    body: ConfirmIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    version = owned(await session.get(StrategyVersion, body.version_id), user)
    version.confirmed = True
    version.state = "checked"
    await audit(
        session,
        user_id=user.id,
        actor=f"user:{user.id}",
        action="strategy.confirm",
        reason="user confirmed the spec in plain words",
        payload={"version_id": version.id},
    )
    await session.commit()
    return {"ok": True, "version_id": version.id, "state": version.state}


@router.get("/strategies")
async def list_strategies(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    rows = await session.scalars(select(Strategy).where(Strategy.user_id == user.id))
    out = []
    for strategy in rows:
        versions = list(
            await session.scalars(
                select(StrategyVersion).where(
                    StrategyVersion.user_id == user.id, StrategyVersion.strategy_id == strategy.id
                )
            )
        )
        out.append(
            {
                "id": strategy.id,
                "name": strategy.name,
                "idea": strategy.idea,
                "versions": [_version(v) for v in versions],
            }
        )
    return out


@router.get("/strategies/{strategy_id}")
async def get_strategy(
    strategy_id: str, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    strategy = owned(await session.get(Strategy, strategy_id), user)
    versions = list(
        await session.scalars(
            select(StrategyVersion).where(
                StrategyVersion.user_id == user.id, StrategyVersion.strategy_id == strategy.id
            )
        )
    )
    return {
        "id": strategy.id,
        "name": strategy.name,
        "idea": strategy.idea,
        "versions": [_version(v) for v in versions],
    }


@router.post("/versions/{version_id}/backtest")
async def backtest_route(
    version_id: str, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    version = owned(await session.get(StrategyVersion, version_id), user)
    if not version.confirmed:
        raise HTTPException(400, "confirm the spec first")
    run = await run_backtest(session, user_id=user.id, version=version)
    await audit(
        session,
        user_id=user.id,
        actor=f"user:{user.id}",
        action="run.backtest",
        reason="user started a backtest",
        payload={"run_id": run.id, "try": run.try_number},
    )
    await session.commit()
    return _run(run)


@router.post("/versions/{version_id}/paper")
async def paper_route(
    version_id: str, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    version = owned(await session.get(StrategyVersion, version_id), user)
    prior = await session.scalar(
        select(Run).where(
            Run.user_id == user.id, Run.version_id == version.id, Run.kind == "backtest", Run.status == "done"
        )
    )
    if prior is None:
        raise HTTPException(400, "backtest this version before paper trading")
    try:
        automation = await start_paper(session, user_id=user.id, version=version)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    await audit(
        session,
        user_id=user.id,
        actor=f"user:{user.id}",
        action="automation.paper",
        reason="user started paper trading",
        payload={"automation_id": automation.id},
    )
    await session.commit()
    return _automation(automation)


@router.post("/versions/{version_id}/approve")
async def approve_route(
    version_id: str, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    version = owned(await session.get(StrategyVersion, version_id), user)
    try:
        approval = await approve_version(session, user_id=user.id, version=version)
    except (LiveBlocked, PermissionError) as error:
        raise HTTPException(400, str(error)) from error
    await audit(
        session,
        user_id=user.id,
        actor=f"user:{user.id}",
        action="strategy.approve",
        reason="user approved this exact version for live",
        payload={"version_id": version.id, "approval_id": approval.id},
    )
    await session.commit()
    return {"ok": True, "approval_id": approval.id}


@router.post("/automations/{automation_id}/live")
async def live_route(
    automation_id: str,
    connection_id: str,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    paper = owned(await session.get(Automation, automation_id), user)
    try:
        live = await promote_to_live(
            session, user_id=user.id, paper=paper, connection_id=connection_id
        )
    except LiveBlocked as error:
        raise HTTPException(400, str(error)) from error
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    await session.commit()
    return _automation(live)


@router.get("/runs")
async def runs(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rows = await session.scalars(select(Run).where(Run.user_id == user.id))
    return [_run(row) for row in rows]


@router.get("/automations")
async def automations(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rows = await session.scalars(select(Automation).where(Automation.user_id == user.id))
    return [_automation(row) for row in rows]


@router.post("/automations/{automation_id}/stop")
async def stop_route(
    automation_id: str, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    automation = owned(await session.get(Automation, automation_id), user)
    await stop_automation(session, user_id=user.id, automation=automation, reason="user stop")
    await session.commit()
    return _automation(automation)


@router.get("/positions")
async def positions(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rows = await session.scalars(select(Position).where(Position.user_id == user.id))
    return [
        {
            "account_id": row.account_id,
            "instrument": row.instrument,
            "qty": str(row.qty),
            "avg_price": str(row.avg_price),
            "realized_pnl": str(row.realized_pnl),
            "book": row.book,
        }
        for row in rows
    ]


@router.get("/orders")
async def orders(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rows = await session.scalars(select(Order).where(Order.user_id == user.id))
    return [
        {
            "id": row.id,
            "instrument": row.instrument,
            "side": row.side,
            "qty": str(row.qty),
            "price": str(row.price),
            "state": row.state,
            "book": row.book,
        }
        for row in rows
    ]


@router.get("/pnl")
async def pnl(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    accounts = list(await session.scalars(select(Account).where(Account.user_id == user.id)))
    fills = list(await session.scalars(select(Fill).where(Fill.user_id == user.id)))
    recs = list(await session.scalars(select(Reconciliation).where(Reconciliation.user_id == user.id)))
    positions = await session.scalars(select(Position).where(Position.user_id == user.id))
    realized = sum((p.realized_pnl for p in positions), Decimal("0"))
    return {
        "realized_pnl": str(realized),
        "accounts": [
            {"id": a.id, "venue": a.venue, "kind": a.kind, "cash": str(a.cash)} for a in accounts
        ],
        "fills": len(fills),
        "reconciliations": [
            {"account_id": r.account_id, "status": r.status, "detail": r.detail} for r in recs
        ],
        "evidence": "live_reconciled" if recs and all(r.status == "matched" for r in recs) else "paper",
    }


@router.post("/accounts/{account_id}/reconcile")
async def reconcile_route(
    account_id: str, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    account = owned(await session.get(Account, account_id), user)
    # Paper/sim: books match themselves. Live reads the venue in the worker.
    row = await reconcile_account(
        session,
        user_id=user.id,
        account=account,
        venue_cash=account.cash,
        venue_positions={
            p.instrument: p.qty
            for p in await session.scalars(
                select(Position).where(Position.user_id == user.id, Position.account_id == account.id)
            )
        },
        book="paper" if account.kind == "sim" else "live",
    )
    await session.commit()
    return {"status": row.status, "detail": row.detail}


@router.get("/audit")
async def audit_log(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rows = await session.scalars(
        select(AuditEvent).where(AuditEvent.user_id == user.id).order_by(AuditEvent.created_at.desc())
    )
    return [
        {
            "id": row.id,
            "actor": row.actor,
            "action": row.action,
            "reason": row.reason,
            "payload": json.loads(row.payload_json),
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]


@router.post("/kill")
async def kill(
    body: KillIn, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
):
    row = await set_kill_switch(session, user_id=user.id, engaged=body.engaged, reason=body.reason)
    await session.commit()
    return {"engaged": row.engaged, "reason": row.reason}


@router.get("/quotes")
async def quotes(session: AsyncSession = Depends(get_session), user: User = Depends(current_user)):
    _ = user
    rows = await session.scalars(select(Quote))
    return [
        {
            "instrument": row.instrument,
            "venue": row.venue,
            "bid": str(row.bid) if row.bid is not None else None,
            "ask": str(row.ask) if row.ask is not None else None,
            "last": str(row.last) if row.last is not None else None,
            "title": row.title,
        }
        for row in rows
    ]


@router.get("/flags")
async def flags():
    settings = get_settings()
    return {"live_trading_enabled": settings.live_trading_enabled}


def _user(user: User) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "whop_user_id": user.whop_user_id,
        "membership_ok": user.membership_ok,
    }


def _connection(row) -> dict:
    return {
        "id": row.id,
        "venue": row.venue,
        "label": row.label,
        "key_id_fingerprint": row.key_id_fingerprint,
        "secret_fingerprint": row.secret_fingerprint,
        "key_version": row.key_version,
        "last_check_ok": row.last_check_ok,
    }


def _version(row: StrategyVersion) -> dict:
    spec = json.loads(row.spec_json)
    return {
        "id": row.id,
        "hash": row.content_hash,
        "state": row.state,
        "confirmed": row.confirmed,
        "plain_words": row.plain_words,
        "spec": spec,
        "compiled_python": row.compiled_python,
    }


def _run(row: Run) -> dict:
    return {
        "id": row.id,
        "kind": row.kind,
        "status": row.status,
        "try_number": row.try_number,
        "warnings": json.loads(row.warnings_json),
        "result": json.loads(row.result_json),
        "version_id": row.version_id,
        "strategy_id": row.strategy_id,
    }


def _automation(row: Automation) -> dict:
    return {
        "id": row.id,
        "stage": row.stage,
        "status": row.status,
        "strategy_id": row.strategy_id,
        "version_id": row.version_id,
        "halt_reason": row.halt_reason,
        "caps": {
            "max_order_notional": str(row.max_order_notional),
            "max_position_notional": str(row.max_position_notional),
            "max_daily_loss": str(row.max_daily_loss),
        },
    }
