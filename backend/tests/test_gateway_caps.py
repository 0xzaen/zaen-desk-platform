from decimal import Decimal

from zaen_desk.auth import create_user
from zaen_desk.core.ids import IdPrefix, new_id
from zaen_desk.models import Account, Automation, utcnow
from zaen_desk.trading.gateway import GatewayError, submit
from zaen_desk.trading.simulator import QuoteTick
from zaen_desk.trading.stop import set_kill_switch


async def test_caps_and_kill_switch(session):
    user = await create_user(session, email="caps@example.com", password="password123")
    account = Account(
        id=new_id(IdPrefix.ACCOUNT),
        user_id=user.id,
        venue="kalshi",
        kind="sim",
        cash=Decimal("10000"),
        created_at=utcnow(),
    )
    auto = Automation(
        id=new_id(IdPrefix.AUTOMATION),
        user_id=user.id,
        strategy_id="stg_x",
        version_id="ver_x",
        account_id=account.id,
        stage="paper",
        status="running",
        max_order_notional=Decimal("5"),
        max_position_notional=Decimal("100"),
        created_at=utcnow(),
        last_data_at=utcnow(),
    )
    session.add_all([account, auto])
    await session.flush()
    quote = QuoteTick("kalshi:X", Decimal("0.40"), Decimal("0.41"))
    try:
        await submit(
            session,
            user_id=user.id,
            automation=auto,
            account=account,
            instrument="kalshi:X",
            side="buy",
            qty=Decimal("20"),
            price=Decimal("0.41"),
            quote=quote,
        )
        raise AssertionError("cap should have refused")
    except GatewayError as error:
        assert error.code == "cap_exceeded"
    await set_kill_switch(session, user_id=user.id, engaged=True, reason="test")
    auto.status = "running"
    try:
        await submit(
            session,
            user_id=user.id,
            automation=auto,
            account=account,
            instrument="kalshi:X",
            side="buy",
            qty=Decimal("1"),
            price=Decimal("0.41"),
            quote=quote,
        )
        raise AssertionError("kill switch should have refused")
    except GatewayError as error:
        assert error.code == "halted"
