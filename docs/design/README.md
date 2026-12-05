# Design notes

These notes explain *why* the service is built the way it is. Each one points at the code that implements it and the tests that prove it. When a note and the code disagree, the code and its tests are right; please open an issue.

## Reading order

If you are new, read them in this order. Each step builds on the one before.

| # | Note | What you learn | Code | Tests |
| :-: | :--- | :--- | :--- | :--- |
| 1 | [cost-model.md](cost-model.md) | Tokens, per-1M prices, the cost formula, cached tokens, `Decimal` money, two worked examples | `services/cost_calculator.py`, `providers/tokenizers/`, `utils/money.py`, `schemas/common.py` | `tests/unit/test_cost_calculator.py`, `tests/unit/test_tokenizer.py`, `tests/unit/test_money.py` |
| 2 | [architecture.md](architecture.md) | Layers (routes → services → repositories), provider interfaces, the estimate and generate flows | `src/app/api/`, `src/app/services/`, `src/app/repositories/`, `src/app/providers/` | `tests/integration/test_estimate_flow.py`, `tests/integration/test_generate_flow.py` |
| 3 | [database.md](database.md) | The six tables, versioned pricing, the idempotent usage ledger, budget buckets | `src/app/db/models/`, `migrations/versions/` | `tests/integration/test_pricing_repo.py`, `tests/integration/test_usage.py` |
| 4 | [adr/](adr/README.md) | Seven short decision records: Decimal money, Postgres `FOR UPDATE` instead of Redis, fail-closed budgets, no raw prompt storage, ... | linked from each ADR | linked from each ADR |
| 5 | [production-scenarios.md](production-scenarios.md) | Eight failure stories: provider down, retries, crash after reserve, estimate vs actual drift | `services/generation_service.py`, `services/budget_service.py` | `tests/integration/test_failure_modes.py`, `tests/integration/test_concurrency.py` |
| 6 | [reservation-sweeper.md](reservation-sweeper.md) | Cleaning up money reserved by requests that crashed | `scripts/expire_reservations.py` | `tests/integration/test_reservation_sweeper.py` |
| 7 | [security.md](security.md) | API keys (plain or hashed), admin scope, rate limits, input limits, log redaction | `api/auth.py`, `api/ratelimit.py`, `core/logging.py` | `tests/integration/test_auth_api.py`, `tests/integration/test_ratelimit_api.py`, `tests/unit/test_logging_redaction.py` |
| 8 | [observability.md](observability.md) | Structured logs, request IDs, Prometheus metrics | `core/logging.py`, `core/metrics.py`, `api/middleware.py` | `tests/unit/test_metrics.py`, `tests/unit/test_middleware.py` |
| — | [prd.md](prd.md) | The original product spec (historical; some plans changed) | — | — |

Code paths are relative to `src/app/` unless they start with `src/`, `scripts/` or `migrations/`.

## The two flows to know by heart

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant API as FastAPI
    participant DB as PostgreSQL
    participant LLM as OpenAI
    Note over C,DB: Estimate: a calculator, never writes
    C->>API: POST /v1/cost/estimate
    API->>DB: read price + budget snapshot
    API-->>C: cost breakdown + budget ALLOW / WARN / BLOCK
    Note over C,LLM: Generate: reserve, call, settle
    C->>API: POST /v1/generate (Idempotency-Key)
    API->>DB: SELECT ... FOR UPDATE, reserve estimate, commit
    API->>LLM: chat completion (no DB lock held)
    LLM-->>API: text + usage
    API->>DB: insert usage row (unique request_id), settle reserved to committed
    API-->>C: text + actual cost
```

If the budget says BLOCK at the reserve step, the provider is never called and you pay nothing. That is the main idea of the project.

## Other docs

- [`../api.md`](../api.md): every endpoint with request and response examples.
- [`../testing.md`](../testing.md): how the test suite is organised.
- [`../demo.md`](../demo.md): the `make demo` walkthrough.
- [`../roadmap.md`](../roadmap.md): ideas deliberately left out of v1.
- [`../../Learning/`](../../Learning/): the study guide and interview questions.
