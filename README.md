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
| `KMS_MASTER_KEY` | required in compose | Base64 32-byte master key for local `LocalKms` |
| `KMS_KEY_ID` | empty | When set, wrap data keys with AWS KMS |
| `WHOP_API_KEY` / `WHOP_PRODUCT_ID` | empty | Membership gate |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | empty | Optional model for spec drafting |

## Staging on AWS (SST)

Infrastructure is defined in `sst.config.ts` (SST v3). Staging lives in AWS
account `692859940880`, region `us-east-1`. Live trading stays off
(`LIVE_TRADING_ENABLED=false`).

### Why RDS `db.t4g.micro`

Staging is kept lean. `db.t4g.micro` is about $12 a month plus 20 GB of gp3
storage. Aurora Serverless v2 cannot scale below 0.5 ACU, which is about $44 a
month if it stays up, so it is the more expensive always-on choice. RDS Proxy
is off.

The VPC has no NAT gateway. Fargate tasks run in public subnets with public
IPs so they can reach Kalshi and Polymarket. RDS stays in private subnets.

### What staging creates

- VPC with two AZs, public and private subnets, internet gateway, Cloud Map
- RDS Postgres 16, `db.t4g.micro`, Single-AZ, 20 GB gp3
- ECS cluster on Fargate
- API service: 0.25 vCPU, 0.5 GB, one task, public load balancer
- Worker service: 0.25 vCPU, 0.5 GB, one task (collectors, paper, guards)
- Dashboard: S3 + CloudFront (`StaticSite`)
- Customer-managed KMS key for envelope encryption
- Session secret generated in the stack (`random.RandomPassword`) and stored
  in Secrets Manager
- Optional SST secrets for Whop and the LLM keys, defaulting to empty

### Secrets

The first deploy needs no manual secret step. The stack generates the session
secret and the database password, and creates the KMS key.

These optional secrets default to empty. Set them only when you want Whop
gating or a hosted model:

```sh
npx sst secret set WhopApiKey --stage staging
npx sst secret set WhopProductId --stage staging
npx sst secret set OpenaiApiKey --stage staging
npx sst secret set AnthropicApiKey --stage staging
```

Do not set `LIVE_TRADING_ENABLED`.

### Deploy

GitHub Actions assumes
`arn:aws:iam::692859940880:role/zaen-desk-platform-github-deploy` with OIDC.
That role and the GitHub OIDC provider must already exist. The workflow
`.github/workflows/deploy.yml` runs `sst deploy --stage staging` on push to
`main` and on `workflow_dispatch` from `main`. No long-lived AWS keys.

Manual deploy from a machine that already has AWS credentials for the account:

```sh
npm install
npx sst deploy --stage staging
```

### Teardown

```sh
npx sst remove --stage staging
```

`removal` is `remove` for every stage except `production`, so staging
resources are deleted rather than retained.

### Estimated monthly cost of staging

Rough us-east-1 on-demand list prices, 730 hours, light traffic:

| Item | Estimate |
|---|---|
| RDS `db.t4g.micro` Single-AZ | $12 |
| RDS gp3 storage, 20 GB | $2 |
| Fargate API, 0.25 vCPU / 0.5 GB | $9 |
| Fargate worker, 0.25 vCPU / 0.5 GB | $9 |
| Application Load Balancer | $16–22 |
| Public IPv4 (ALB + two tasks) | $15 |
| KMS customer-managed key | $1 |
| Secrets Manager session secret | $0.40 |
| Cloud Map, CloudFront, S3, logs, ECR | $3–6 |
| **Total** | **about $70–80** |

A NAT gateway would add about $33–65 and is omitted. Data transfer, extra
log volume, and a custom domain are extra.

## What is stubbed in this MVP

- Linux sandbox for user-written Python (v2). The MVP runs a validated spec.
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
