from conftest import auth, signup


async def test_signup_and_login(client):
    token = await signup(client, "a@example.com")
    me = await client.get("/v1/me", headers=auth(token))
    assert me.status_code == 200
    assert me.json()["email"] == "a@example.com"


async def test_users_cannot_read_each_others_strategies(client):
    token_a = await signup(client, "alice@example.com")
    token_b = await signup(client, "bob@example.com")
    draft = await client.post(
        "/v1/agent/draft",
        headers=auth(token_a),
        json={"idea": "Buy Kalshi KXTEST-YES when below 0.40 and sell above 0.60"},
    )
    assert draft.status_code == 200, draft.text
    strategy_id = draft.json()["strategy_id"]
    listed_b = await client.get("/v1/strategies", headers=auth(token_b))
    assert listed_b.json() == []
    stolen = await client.get(f"/v1/strategies/{strategy_id}", headers=auth(token_b))
    assert stolen.status_code == 404
    confirm = await client.post(
        "/v1/strategies/confirm",
        headers=auth(token_b),
        json={"version_id": draft.json()["version_id"]},
    )
    assert confirm.status_code == 404


async def test_users_cannot_read_each_others_keys_runs_or_audit(client):
    token_a = await signup(client, "alice2@example.com")
    token_b = await signup(client, "bob2@example.com")
    added = await client.post(
        "/v1/connections",
        headers=auth(token_a),
        json={
            "venue": "kalshi",
            "key_id": "kalshi-key-aaaa",
            "secret": "-----BEGIN PRIVATE KEY-----\nMIIB\n-----END PRIVATE KEY-----",
        },
    )
    assert added.status_code == 200, added.text
    connection_id = added.json()["id"]
    assert "secret" not in added.json()
    listed_b = await client.get("/v1/connections", headers=auth(token_b))
    assert listed_b.json() == []
    rotate = await client.post(
        f"/v1/connections/{connection_id}/rotate",
        headers=auth(token_b),
        json={"venue": "kalshi", "key_id": "x", "secret": "y"},
    )
    assert rotate.status_code == 404
    draft = await client.post(
        "/v1/agent/draft",
        headers=auth(token_a),
        json={"idea": "Buy KXTEST-YES below 0.40 sell above 0.55 10 contracts"},
    )
    version_id = draft.json()["version_id"]
    await client.post("/v1/strategies/confirm", headers=auth(token_a), json={"version_id": version_id})
    run = await client.post(f"/v1/versions/{version_id}/backtest", headers=auth(token_a))
    assert run.status_code == 200, run.text
    runs_b = await client.get("/v1/runs", headers=auth(token_b))
    assert runs_b.json() == []
    audit_b = await client.get("/v1/audit", headers=auth(token_b))
    assert audit_b.json() == []
    positions_b = await client.get("/v1/positions", headers=auth(token_b))
    assert positions_b.json() == []
