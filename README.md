# Zaen Desk platform

Open-source (MIT) multi-user platform for Zaen Desk, a Kalshi and Polymarket
analysis community. Subscribers describe a prediction-market strategy in plain
English. The agent turns it into a validated spec, the user confirms it, and
the same spec runs as a backtest, then paper trading, then live — live stays
off until a server flag is enabled after legal review.

Funds stay in the user's own Kalshi or Polymarket US account. The platform
places orders with the user's API keys and never holds balances.

Polymarket international is data and backtests only. Its docs list the United
States as close-only.

Trading logic, venue standing, redaction, Kalshi signing, and collectors are
adapted from Latent Research, the owner's private single-operator system, with
permission to reuse that code. Equities, Alpaca, Coinbase, Hyperliquid, iOS,
and host-agent infrastructure were dropped. Recorded venue data is not in this
repository; tests use synthetic fixtures.

## Architecture

```
frontend/          React dashboard (cream #F5F0E6 on #0B0D10)
backend/           FastAPI, SQLAlchemy, Postgres
  zaen_desk.auth     sign-up, login, sessions; Whop membership hook
  zaen_desk.vault    envelope encryption for venue keys
  zaen_desk.agent    plain English → strategy spec
  zaen_desk.trading  gateway, ledger, simulator, fees, guards, stop, recon
  zaen_desk.venues   Kalshi production adapter, Polymarket US order adapter
  zaen_desk.data     public collectors; synthetic tapes for tests
  zaen_desk.worker   collectors, paper steps, guards
```

Design rules kept from Latent:

1. Stage (backtest, paper, live) is stored and enforced at one gateway.
2. The same strategy spec runs in every stage.
3. One ledger, reconciled with the venue when a live account is connected.
4. Guards are plain code. Stale data halts. A kill switch stops everything.
5. Agents get capabilities, never credentials.

Every user-owned row carries `user_id`.

## Run locally with Docker Compose

You need Docker and Docker Compose.

```sh
docker compose up --build
```

- Dashboard: http://localhost:8080
- API: http://localhost:8000/v1/health
- Postgres: localhost:5432 (user `zaen`, password `zaen`, database `zaen`)

Compose uses host networking so the API, worker, and database can talk on
nested Docker hosts.

Create an account on the dashboard, draft a strategy, confirm the spec,
backtest, then start paper trading. Live promotion returns an error while
`LIVE_TRADING_ENABLED` is false.

The compose file uses a local-only KMS master key. Replace `KMS_MASTER_KEY`
and `SESSION_SECRET` before any shared host.

## Run without Docker

Python 3.13 and Node 22.

```sh
# Postgres 16 on localhost, or use SQLite for a quick try:
cd backend
uv venv --python 3.13
source .venv/bin/activate
uv pip install -e ".[dev]"
export DATABASE_URL=sqlite+aiosqlite:///./zaen.db
export KMS_MASTER_KEY=$(python -c "import os,base64; print(base64.b64encode(os.urandom(32)).decode())")
export LIVE_TRADING_ENABLED=false
uvicorn zaen_desk.main:app --reload --port 8000

# another terminal
python -m zaen_desk.worker

# another terminal
cd frontend
npm install
npm run dev
```

Dashboard in this mode: http://localhost:5173

## Tests

```sh
cd backend && pytest -q
cd frontend && npm test && npm run build
```

CI runs the same commands.

## Whop membership hook

Sign-up is open when `WHOP_API_KEY` and `WHOP_PRODUCT_ID` are unset.
When both are set, `zaen_desk.whop.membership_allows` is the gate used by
sign-up and login. Point that function at the current Whop memberships API
before charging members.

## Configuration

See `.env.example`. Important flags:

| Variable | Default | Meaning |
|---|---|---|
| `LIVE_TRADING_ENABLED` | `false` | Server-wide live order switch |
| `KMS_MASTER_KEY` | required in compose | Base64 32-byte master key |
| `WHOP_API_KEY` / `WHOP_PRODUCT_ID` | empty | Membership gate |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | empty | Optional model for spec drafting |

## What is stubbed in this MVP

- Linux sandbox for user-written Python (v2). The MVP runs a validated spec.
- Cloud KMS (local wrap/unwrap is in place).
- Live order worker sending to venues (adapters exist; the flag stays off).
- Postgres row-level security (queries are scoped; RLS can be added next).
- Alembic history (tables are created on startup).
- Improvement loops, Discord/Telegram alerts, mobile.

## Disclaimer

This software can send orders that lose money. Backtest and paper results are
hypothetical. Nothing here is investment advice. See `SECURITY.md` for key
handling.

## License

MIT. Copyright Zaen Desk.
