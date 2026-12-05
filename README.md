# Token Cost Estimator: know what an LLM call costs before you pay for it

[![CI](https://github.com/pranjulya/token-fin-cost-estimator-genAI/actions/workflows/ci.yml/badge.svg)](https://github.com/pranjulya/token-fin-cost-estimator-genAI/actions/workflows/ci.yml)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/downloads/)
[![mypy strict](https://img.shields.io/badge/mypy-strict-blue.svg)](https://mypy.readthedocs.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A FastAPI + PostgreSQL service that counts tokens, prices a prompt **before** it reaches the model, refuses calls that would break a team's budget, and reconciles the estimate with the real bill afterwards.

It is a teaching project. The code is small enough to read in an afternoon, and it uses the same patterns as a real GenAI FinOps platform: exact `Decimal` money, versioned prices, row-locked budgets, an idempotent usage ledger, and Prometheus metrics.

You do **not** need an OpenAI key or a credit card. Everything except the one endpoint that calls a real model works offline, and `make demo` runs the full story with a fake model.

## What you will learn

| Topic | Where to look |
| :--- | :--- |
| How LLM billing works: tokens, per-1M prices, cached-token discounts | [`docs/design/cost-model.md`](docs/design/cost-model.md) |
| Why money must never be a `float`, and how to keep it exact end to end | `src/app/utils/money.py`, [ADR-001](docs/design/adr/ADR-001-decimal-money.md) |
| Enforcing a budget under concurrency with `SELECT ... FOR UPDATE` | `src/app/repositories/budget_repository.py`, `tests/integration/test_concurrency.py` |
| The reserve, call, settle pattern, so a blocked request costs $0 | `src/app/services/generation_service.py` |
| Idempotency: a retried request is never billed twice | `src/app/db/models/request_ledger.py`, `tests/integration/test_generate_flow.py` |
| Layered FastAPI design: routes → services → repositories, with providers behind interfaces | [`docs/design/architecture.md`](docs/design/architecture.md) |
| Production basics: API keys, rate limits, structured logs, metrics, migrations, CI | [`docs/design/`](docs/design/README.md) |

New to the codebase? Follow the reading order in [`docs/design/README.md`](docs/design/README.md), then try the questions in [`Learning/`](Learning/).

## How it works

```mermaid
flowchart LR
    C[Client] -->|1. estimate| E[POST /v1/cost/estimate]
    E --> T[count tokens<br/>tiktoken]
    T --> P[look up price<br/>per 1M tokens]
    P --> B{budget check}
    B -->|ALLOW / WARN / CRITICAL / BLOCK| C
    C -->|2. generate| G[POST /v1/generate]
    G --> R[reserve estimate<br/>FOR UPDATE]
    R -->|BLOCK| X[403, provider never called]
    R -->|ALLOW| L[call LLM]
    L --> S[record usage + settle<br/>actual cost, variance]
    C -->|or report usage yourself| U[POST /v1/usage]
    U --> S
    S --> A[(PostgreSQL)]
    A --> Q[GET /v1/cost/by-team<br/>by-model, by-endpoint]
```

- **Estimate** is a calculator. It never writes anything and always returns `200`, even when the budget says `BLOCK`.
- **Generate** is the only path that spends money. It reserves the estimate inside a row lock, calls the model without holding the lock, then settles the real cost. It is off by default.
- **Usage** lets an app that calls the model itself report what it used, so its spend still shows up in budgets and reports.

## Quickstart

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) (it installs Python 3.12 for you), `make`, and [Docker](https://docs.docker.com/get-docker/) for the database.

```bash
git clone https://github.com/pranjulya/token-fin-cost-estimator-genAI.git && cd token-fin-cost-estimator-genAI
cp .env.example .env    # local settings: database URLs and dev API keys
make db-up              # start PostgreSQL in Docker on localhost:5432
make setup              # install dependencies, create databases, migrate, seed prices
make run                # API on http://127.0.0.1:8000 (interactive docs at /docs)
```

In a second terminal, price a prompt:

```bash
curl -s -X POST http://127.0.0.1:8000/v1/cost/estimate \
  -H "X-API-Key: dev-user-key" -H "Content-Type: application/json" \
  -d '{"provider": "openai", "model": "gpt-4o",
       "input": "Analyze quarterly cloud spend and generate executive summary.",
       "expected_output_tokens": 500}'
```

```json
{
  "request_id": "req_8a4850ba34144759b03a9ccb",
  "provider": "openai",
  "model": "gpt-4o",
  "estimated_input_tokens": 9,
  "estimated_output_tokens": 500,
  "estimated_input_cost": "0.0000225",
  "estimated_cached_input_cost": "0",
  "estimated_output_cost": "0.005",
  "estimated_total_cost": "0.0050225",
  "currency": "USD",
  "pricing_version": 1,
  "budget": { "status": "ENABLED", "remaining_before_request": null, "remaining_after_estimate": null }
}
```

`"status": "ENABLED"` with `null` amounts means no budget applies to this request (it has no `team_id` or `application_id` with a budget). The worked example below adds one.

Run `make test` to check everything works (it needs the same database). Run `make demo` to see the whole story in one command.

**Already have PostgreSQL 14+?** Skip `make db-up`, and change `APP_DATABASE_URL` and `TEST_DATABASE_URL` in `.env` to point at your server. `make setup` creates both databases for you, so you don't need `psql`.

**Prefer everything in Docker?** `docker compose up --build` starts the database and the API together (seeded, same dev keys, port 8000).

## Running without paid keys

| Feature | Needs an OpenAI key? |
| :--- | :--- |
| Estimates, prices, budgets, usage reporting, spend reports, alerts, metrics | No |
| `make demo` (uses a built-in fake model, prints every step) | No |
| `make test` (the model is faked in tests) | No |
| `POST /v1/generate` (calls the real model and spends money) | **Yes** |

`/v1/generate` returns `503 GENERATION_DISABLED` until you set `APP_GENERATE_ENABLED=true` and `APP_OPENAI_API_KEY=sk-...` in `.env`. `APP_OPENAI_BASE_URL` points it at any OpenAI-compatible server instead.

tiktoken downloads its tokenizer files (about 2 MB) the first time it counts tokens, and works offline after that. Offline on first use, it falls back to a characters-÷-4 estimate and logs `tiktoken_unavailable_using_heuristic`.

## Worked example: estimate, budget, real bill

The seeded `gpt-4o` price is $2.50 per 1M input tokens, $1.25 per 1M cached input tokens and $10.00 per 1M output tokens. These are **sample prices for learning**; check the provider's pricing page before trusting a number.

**1. Give the team a $10 monthly budget** (admin key):

```bash
curl -s -X POST http://127.0.0.1:8000/v1/budgets \
  -H "X-API-Key: dev-admin-key" -H "Content-Type: application/json" \
  -d '{"scope_type": "TEAM", "scope_id": "analytics", "period_type": "MONTHLY", "limit_amount": "10.00"}'
```

**2. Estimate for that team.** Add `"team_id": "analytics"` to the estimate above:

| | Tokens | Rate per 1M | Cost |
| :--- | ---: | ---: | ---: |
| Input | 9 | $2.50 | $0.0000225 |
| Output (expected) | 500 | $10.00 | $0.005 |
| **Estimate** | | | **$0.0050225** |

```json
"budget": { "status": "ALLOW", "remaining_before_request": "10", "remaining_after_estimate": "9.9949775" }
```

**3. Report what the call really used.** The provider said 1,000 prompt tokens (100 of them cached) and 400 output tokens. Send the *uncached* part as `actual_input_tokens`:

```bash
curl -s -X POST http://127.0.0.1:8000/v1/usage \
  -H "X-API-Key: dev-user-key" -H "Content-Type: application/json" \
  -d '{"request_id": "req_demo_001", "provider": "openai", "model": "gpt-4o", "team_id": "analytics",
       "estimated_cost": "0.0075", "actual_input_tokens": 900, "cached_input_tokens": 100, "actual_output_tokens": 400}'
```

| | Tokens | Rate per 1M | Cost |
| :--- | ---: | ---: | ---: |
| Uncached input | 900 | $2.50 | $0.00225 |
| Cached input | 100 | $1.25 | $0.000125 |
| Output | 400 | $10.00 | $0.004 |
| **Actual** | | | **$0.006375** |

The response includes `"actual_cost": "0.006375"`, `"variance_amount": "-0.001125"` and `"variance_percent": "-15.00"`: the $0.0075 estimate was 15 % high. Sending the same `request_id` again returns the same record and does not count the spend twice.

**4. See where the money went:**

```bash
curl -s http://127.0.0.1:8000/v1/cost/by-team -H "X-API-Key: dev-user-key"
# [{"key":"analytics","cost":"0.0063750000","requests":1}]
```

The full derivation, the cached-token rules and the edge cases are in [`docs/design/cost-model.md`](docs/design/cost-model.md).

## The demo

```bash
make demo
```

The demo runs the API in-process against its own `<your database>_demo` database (your dev data is untouched) with a fake model, and walks through three beats:

```text
== Beat 1: Normal request ==
  [estimate] status=200 budget=ALLOW cost=0.00101
  [usage] status=201 actual_cost=0.0003375 variance=0.0003375

== Beat 2: Large request (blocked before provider) ==
  [estimate] status=200 budget=BLOCK
  [generate] status=403 code=BUDGET_EXCEEDED

== Beat 3: Multiple requests -> threshold + alert ==
  [summary] requests=7 cost=0.0023625000
  [by-model] model=gpt-4o cost=0.0023625000
  [alerts] count=1
  [ack] alert_id=1 -> 200

Demo complete: all three beats passed.
```

The demo also prints structured log lines between these beats. They are part of the lesson: each request logs its spans (tokenization, pricing lookup, LLM call). Read [`docs/demo.md`](docs/demo.md) for what each beat proves.

## API at a glance

Every `/v1` route needs `X-API-Key: <key>` (or `Authorization: Bearer <key>`). Routes marked *admin* need a key from `APP_ADMIN_API_KEYS`. Errors always look like `{"error": {"code": "...", "message": "...", "request_id": "..."}}`.

| Method and path | What it does |
| :--- | :--- |
| `POST /v1/cost/estimate` | Count tokens, price them, check the budget. Never writes |
| `POST /v1/generate` | Reserve, call the model, settle. Send an `Idempotency-Key` header (1–128 characters). Off by default |
| `POST /v1/usage` · `GET /v1/usage` · `GET /v1/usage/summary` | Report and list actual usage |
| `GET /v1/cost/by-model` · `/by-team` · `/by-endpoint` | Spend reports |
| `POST /v1/budgets` · `GET /v1/budgets/{id}` · `PATCH /v1/budgets/{id}` | Budgets (*admin*) |
| `GET /v1/models/pricing` · `POST /v1/models/pricing` | Prices (*admin* to add a version) |
| `GET /v1/alerts` · `GET /v1/alerts/{id}` · `POST /v1/alerts/{id}/acknowledge` | Budget-threshold and cost-anomaly alerts (*admin*) |
| `GET /health` · `GET /ready` · `GET /metrics` | Liveness, readiness (checks the DB), Prometheus metrics. No key needed |

Request and response examples for each route are in [`docs/api.md`](docs/api.md). The live OpenAPI page is at `http://127.0.0.1:8000/docs`.

## Project structure

```text
src/app/
├── api/            HTTP layer: routes, auth, rate limits, middleware, error handlers
├── core/           settings, exceptions, logging, metrics, audit events
├── domain/         pure rules (budget decisions, alerts), no FastAPI or SQLAlchemy
├── services/       orchestration: estimator, cost calculator, budgets, usage, generation
├── repositories/   all SQL, including the FOR UPDATE budget locks
├── providers/      interfaces + implementations: tokenizers, pricing, LLM (OpenAI over httpx)
├── schemas/        Pydantic request and response models (money as strings)
├── db/             engine, session, ORM models
└── utils/          Decimal money helpers
migrations/         Alembic migrations
scripts/            create databases, seed prices, demo, reservation sweeper, security scan
tests/              unit/, integration/ (real Postgres), contract/ (API surface)
docs/               api.md, demo.md, testing.md, roadmap.md, PLAN.md
docs/design/        design notes, ADRs and the original PRD (start at docs/design/README.md)
Learning/           study guide and interview questions
```

## Tests and quality checks

```bash
make test             # whole suite against TEST_DATABASE_URL (216+ tests)
make coverage         # same, fails under 80 % coverage
make lint             # ruff check + format check
make typecheck        # mypy --strict on src/
make security-check   # audit locked dependencies + scan for committed secrets
```

The tests need PostgreSQL even for unit tests, because the test setup creates the tables once per run. They drop and recreate tables in `TEST_DATABASE_URL`, so never point it at a database you care about. CI runs the same checks on every pull request and also builds and boots the Docker image. See [`docs/testing.md`](docs/testing.md).

## Troubleshooting

| Symptom | Fix |
| :--- | :--- |
| `connection refused` on `localhost:5432` during `make setup` or `make test` | Run `make db-up` first (is Docker running?), or point the URLs in `.env` at your own Postgres |
| `make db-up` says port 5432 is already allocated | A local Postgres is using it. Stop it, or use it: skip `make db-up` and edit the URLs in `.env` |
| `password authentication failed` | The URLs in `.env` don't match your server's user and password |
| Every `/v1` call returns `401 UNAUTHORIZED` | Send `X-API-Key: dev-user-key`, and check that `.env` exists (`cp .env.example .env`) and the server was restarted after editing it |
| `403 FORBIDDEN` on budgets, alerts or adding a price | That route needs an admin key: `dev-admin-key` |
| `404 MODEL_PRICING_NOT_FOUND` | The model has no price yet. Run `make seed`, or add one with `POST /v1/models/pricing` |
| `503 GENERATION_DISABLED` | Expected without a key. See [Running without paid keys](#running-without-paid-keys) |
| `[Errno 98] address already in use` on `make run` | Something else uses port 8000. Run `uv run uvicorn app.main:app --reload --port 8001` |
| Token counts look rough and the log says `tiktoken_unavailable_using_heuristic` | tiktoken could not download its files. Connect once and it caches them |
| `409 GENERATION_ALREADY_RECORDED` | That `Idempotency-Key` was already used. Send a new one for a new request |

## Contributing, security, license

- How to contribute: [CONTRIBUTING.md](CONTRIBUTING.md). Planned features with acceptance criteria are in [`docs/PLAN.md`](docs/PLAN.md).
- Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).
- [MIT License](LICENSE).
