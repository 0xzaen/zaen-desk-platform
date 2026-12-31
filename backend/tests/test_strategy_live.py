import base64
from decimal import Decimal

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

from conftest import auth, signup
from zaen_desk.agent import draft_from_text
from zaen_desk.strategies.compiler import compile_spec
from zaen_desk.strategies.runtime import SpecStrategy
from zaen_desk.strategies.spec import plain_words
from zaen_desk.trading.fees import kalshi_taker_fee
from zaen_desk.trading.simulator import QuoteTick, try_fill
from zaen_desk.venues.fake import FakeVenue
from zaen_desk.venues.kalshi import KalshiKeys
from zaen_desk.venues.polymarket_us import PolymarketUSKeys


def test_draft_and_plain_words():
    spec = draft_from_text("On Kalshi buy KXBTC-YES when below 0.30 and sell above 0.50, 5 contracts")
    assert spec.venue == "kalshi"
    assert spec.market == "KXBTC-YES"
    words = plain_words(spec)
    assert "Kalshi" in words
    source, digest, _ = compile_spec(spec)
    assert "class Strategy" in source
    assert len(digest) == 64


def test_runtime_enters_and_exits():
    spec = draft_from_text("Buy KXTEST-YES below 0.40 sell above 0.60")
    strat = SpecStrategy(spec)
    buy = strat.on_quote(QuoteTick("kalshi:KXTEST-YES", Decimal("0.30"), Decimal("0.32")), Decimal("0"))
    assert buy is not None and buy.side == "buy"
    sell = strat.on_quote(QuoteTick("kalshi:KXTEST-YES", Decimal("0.70"), Decimal("0.72")), Decimal("10"))
    assert sell is not None and sell.side == "sell"


def test_simulator_and_fees():
    fill = try_fill(
        side="buy",
        order_type="limit",
        qty=Decimal("10"),
        limit=Decimal("0.50"),
        quote=QuoteTick("x", Decimal("0.40"), Decimal("0.42")),
    )
    assert fill is not None
    assert fill.price == Decimal("0.42")
    fee = kalshi_taker_fee(Decimal("10"), Decimal("0.50"))
    assert fee > 0


async def test_backtest_paper_and_live_flag(client):
    token = await signup(client, "trader@example.com")
    draft = await client.post(
        "/v1/agent/draft",
        headers=auth(token),
        json={"idea": "Buy KXTEST-YES when below 0.40 and sell above 0.55, 10 contracts"},
    )
    version_id = draft.json()["version_id"]
    blocked = await client.post(f"/v1/versions/{version_id}/backtest", headers=auth(token))
    assert blocked.status_code == 400
    await client.post("/v1/strategies/confirm", headers=auth(token), json={"version_id": version_id})
    run = await client.post(f"/v1/versions/{version_id}/backtest", headers=auth(token))
    assert run.status_code == 200, run.text
    body = run.json()
    assert "warnings" in body
    paper = await client.post(f"/v1/versions/{version_id}/paper", headers=auth(token))
    assert paper.status_code == 200, paper.text
    automation_id = paper.json()["id"]
    live = await client.post(
        f"/v1/automations/{automation_id}/live",
        headers=auth(token),
        params={"connection_id": "con_none"},
    )
    assert live.status_code == 400
    assert "disabled" in live.json()["detail"]
    flags = await client.get("/v1/flags")
    assert flags.json()["live_trading_enabled"] is False
    kill = await client.post("/v1/kill", headers=auth(token), json={"engaged": True, "reason": "test"})
    assert kill.json()["engaged"] is True


async def test_fake_venue_place():
    venue = FakeVenue()
    from zaen_desk.venues.protocol import VenueOrderRequest

    order = await venue.place(
        VenueOrderRequest(
            client_order_id="ord_1",
            instrument="kalshi:X",
            side="buy",
            qty=Decimal("1"),
            price=Decimal("0.4"),
        )
    )
    assert order.venue_order_id.startswith("fake-")


def test_kalshi_and_polymarket_signing():
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()
    headers = KalshiKeys("kid", pem).headers("GET", "/trade-api/v2/portfolio/balance")
    assert headers["KALSHI-ACCESS-KEY"] == "kid"
    assert headers["KALSHI-ACCESS-SIGNATURE"]
    raw = key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    secret = base64.b64encode(raw).decode()
    pm = PolymarketUSKeys("uuid-key", secret).headers("GET", "/v1/account/balances")
    assert pm["X-PM-Access-Key"] == "uuid-key"
    assert pm["X-PM-Signature"]
