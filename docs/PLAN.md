# Feature plan

This file lists the next pieces of work for this repo, **ranked by how much a student learns from building them**. Nothing here is implemented yet. Each item has a scope (what is in, what is out) and acceptance criteria you can turn into tests.

Pick one item per pull request. Every item that changes behaviour needs a regression test that fails before the change and passes after it (see [CONTRIBUTING.md](../CONTRIBUTING.md)).

- **Part A** is correctness work on budgets and billing. Each item needs a design decision from the maintainer before anyone codes it, so the decision is written down first.
- **Part B** is new features, ranked by learning value.
- **Part C** is housekeeping.

Size: **S** is about a day, **M** is a few days, **L** is a week or more.

---

## Part A: budget and billing correctness (decide first)

Found during the December 2026 review. Each item was confirmed by reading the code. Nothing here returns a wrong *estimate*; the risk is that a *budget* can drift from what was really spent.

### A1. Per-request reservations (L, highest learning value)

**Problem.** A reservation is only an amount added to a period row (`budget_consumption.reserved_amount`), so the system cannot tell which request a held dollar belongs to. Two things follow:

- `settle` and `release` recompute the period key from the current time (`period_key_for(now)` in `services/budget_service.py`). A DAILY budget reserved at 23:59 UTC and settled at 00:00 UTC commits the cost to the new day and leaves yesterday's hold in place.
- The reservation sweeper (`scripts/expire_reservations.py`) treats a whole period row as stale when its `updated_at` is older than 15 minutes, and zeroes all of `reserved_amount`. A busy row keeps an orphaned hold forever; a quiet row can lose the hold of a call that is still running.

**Decision needed.** Add a `budget_reservations` table (one row per request: `request_id`, `budget_id`, `period_key`, `amount`, `status`, `expires_at`), or store `period_key` on the request ledger and keep the aggregate rows? The table is the cleaner design and the better lesson.

**Scope.** In: reserve writes a reservation row in the same transaction as the aggregate update; settle and release look it up by `request_id` and use *its* `period_key`; the sweeper expires individual reservations. Out: changing budget periods or the public API.

**Acceptance criteria.**
- A reserve at 23:59:59 UTC and a settle at 00:00:01 UTC (frozen clock in the test) commit to the *reserve* day, and that day's `reserved_amount` returns to 0.
- With one orphaned $5 reservation and a fresh $1 reservation on the same row, the sweeper releases exactly $5.
- A reservation younger than the timeout is never released, however quiet its row is.
- `docs/design/reservation-sweeper.md` describes the new behaviour and loses its "current behaviour" warning.

### A2. STRICT budgets when the real cost beats the estimate (M)

**Problem.** `settle` with actual > estimate commits the full actual without another budget decision (`apply_overage` path in `budget_service.settle`). A STRICT budget can end a period above its limit. The provider has already been paid, so the money cannot be refused; the question is what to record and what to block next.

**Decision needed.** Options: (a) accept the overage, raise a `BUDGET_OVERRUN` alert and block all further requests until the period resets; (b) reserve a safety margin (for example estimate × 1.2) for STRICT budgets; (c) both.

**Acceptance criteria.** A test where the actual cost pushes `committed` above `limit` produces the chosen alert, and the next `/v1/generate` for that scope returns `403 BUDGET_EXCEEDED`.

### A3. Currency on budgets vs prices (S)

**Problem.** Budgets have a `currency`, prices have a `currency`, and nothing compares them. A EUR budget is reduced by USD amounts.

**Decision needed.** Reject mismatches (`422 CURRENCY_MISMATCH` when creating a budget whose currency has no prices, and a fail-closed error at reserve time), or add FX conversion with a dated rate table. Rejecting is the honest v1.

**Acceptance criteria.** A EUR budget plus a USD-priced model gives a clear error at estimate and generate time, never a silent subtraction.

### A4. Retrying a FAILED generate (S)

**Problem.** Any existing ledger row makes a repeated `Idempotency-Key` return `409`, including rows the sweeper marked `FAILED`. A comment in `scripts/expire_reservations.py` says FAILED keys can be retried; the code says no.

**Decision needed.** Allow a retry of a `FAILED` key (move the row back to `IN_FLIGHT` atomically), or keep the 409 and fix the comment and docs.

**Acceptance criteria.** The chosen behaviour has a test in `tests/integration/test_generate_flow.py`, and the comment, `docs/design/database.md` and `docs/api.md` agree with it.

### A5. Two simultaneous `POST /v1/usage` with the same new `request_id` (S)

**Problem (suspected, not reproduced).** `record()` checks for an existing row, then inserts. Two parallel requests can both pass the check; the loser hits the unique constraint, which is not caught on this path and would surface as `500`.

**Acceptance criteria.** A concurrency test (pattern: `tests/integration/test_concurrency.py`) fires two parallel posts with one new `request_id`: both return the same record, and exactly one usage row exists.

### A6. Smaller behaviour questions (S each)

| Question | Today | Suggested |
| :--- | :--- | :--- |
| Usage reported without `estimated_cost` | Variance is measured against $0, so `variance_amount` equals the actual cost and the anomaly rules see a "variance" | Store `variance_amount` and `variance_percent` as `null` |
| Estimate with no applicable budget | `budget.status` is `"ENABLED"` with `null` amounts | Rename to `"NO_BUDGET"` (breaking change for clients; needs a version note) |
| A request that lands exactly on the limit | `BLOCK` (decision is `fraction >= 1.0`) | Decide whether spending the last cent is allowed; document either way |
| Reasoning models (`o1-mini` and later) | The provider always sends `max_tokens`, which these models reject | Send `max_completion_tokens` for them. Check OpenAI-compatible servers (`APP_OPENAI_BASE_URL`) still work |
| `actual_input_tokens` on `/v1/usage` | Must be the *uncached* count (documented in `docs/design/cost-model.md`) | Optionally accept `prompt_tokens` + `cached_tokens` as the provider reports them, and split server-side |

---

## Part B: features, ranked by learning value

### B1. Mock LLM provider so `/v1/generate` runs without a key (M)

**Why.** The reserve, call, settle loop is the heart of the project, and today students can only see it inside `make demo` or the tests. A mock provider lets them drive it with curl.

**Scope.** In: `APP_LLM_PROVIDER=openai|mock`; the mock returns deterministic text and realistic `usage` (prompt tokens from the tokenizer, configurable completion and cached tokens, optional delay and failure rate); boot guard refuses `mock` in production. Out: streaming.

**Acceptance criteria.**
- With `APP_GENERATE_ENABLED=true` and `APP_LLM_PROVIDER=mock`, the README generate curl returns `200` with `actual_cost` and `variance_*` filled in.
- A configured failure rate of 1.0 returns `502 PROVIDER_ERROR` and releases the reservation (budget `reserved_amount` back to its previous value).
- `APP_ENVIRONMENT=production` with `APP_LLM_PROVIDER=mock` refuses to start.
- `scripts/demo.py` uses the same mock instead of its private fake.

### B2. Count chat-format overhead in estimates (S)

**Why.** Teaches the difference between "text tokens" and "billed prompt tokens". Chat Completions adds a few tokens per message for the role and separators, so estimates run a little low today.

**Scope.** In: an optional `messages` array on estimate and generate (`[{"role", "content"}]`), counted with per-message overhead from OpenAI's published counting recipe for the model family; plain `input` stays supported and counts as one user message. Out: tools and images.

**Acceptance criteria.** For three recorded real requests (fixtures with the provider's `prompt_tokens`), the estimate matches `prompt_tokens` exactly. The overhead constants live in one place with a link to their source.

### B3. Model aliases and snapshot names (S)

**Why.** Teaches data modelling for a moving target. Providers answer with dated snapshots (`gpt-4o-2024-08-06`) and accept aliases (`gpt-4o-latest`). Generate already prices under the requested model; estimates and `/v1/usage` still need an exact pricing row.

**Scope.** In: a `model_aliases` table (`alias → model`) seeded with common snapshot patterns; pricing lookup resolves aliases; responses include both `model` and `resolved_model`. Out: automatic discovery of new snapshots.

**Acceptance criteria.** `POST /v1/usage` with `model=gpt-4o-2024-08-06` is priced with the `gpt-4o` row and records `pricing_version`. An unknown model still returns `404 MODEL_PRICING_NOT_FOUND`.

### B4. A second provider: Anthropic (M)

**Why.** Proves the provider interfaces are real (see `docs/roadmap.md` item 4). Different tokenizer, different usage fields (`input_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens`), different cache pricing (cache writes cost *more* than normal input).

**Scope.** In: an Anthropic `LLMProvider` over httpx, an Anthropic token counter (the provider's count-tokens endpoint when a key is set, the heuristic otherwise, clearly labelled), cache-write pricing as a fourth optional rate. Out: tool use, streaming.

**Acceptance criteria.** Unit tests with recorded responses (no network) cover usage mapping for cache reads and writes; the cost formula in `docs/design/cost-model.md` gains the cache-write term; `provider=anthropic` estimates work with seeded sample prices.

### B5. Price list as data with a source and a date (M)

**Why.** Teaches operational data hygiene. Prices change and models are retired; `scripts/seed_pricing.py` is a hard-coded snapshot (it still lists `gpt-4-turbo` with an invented cached price and the deprecated `o1-mini`).

**Decision needed.** Where prices come from: a reviewed YAML file in the repo (recommended for a teaching project), or a fetch from a provider page or third-party price API.

**Scope.** In: `pricing/prices.yaml` with `source_url` and `checked_on` per model; `scripts/import_pricing.py` inserts a new version only when a rate changes, with `effective_from`; a CI check fails when `checked_on` is older than 90 days (warning, not failure, on forks). Out: automatic scraping.

**Acceptance criteria.** Importing the same file twice creates no new versions; changing one rate creates exactly one new version, and old usage rows keep their old `pricing_version` and cost.

### B6. Budget burn-down and forecast endpoint (M)

**Why.** Teaches time-series SQL and honest forecasting. "At this rate, team analytics hits its limit on the 23rd."

**Scope.** In: `GET /v1/budgets/{id}/forecast` returning spend so far, daily average over the last N days, projected period total, projected exhaustion date (or `null`), and the method used. Out: ML forecasting.

**Acceptance criteria.** With seeded usage over 10 days (frozen clock), the projection matches a hand-computed value in the test; a period with no usage returns `null` projections, not a division error.

### B7. Unit tests that run without PostgreSQL (S)

**Why.** Teaches test architecture. Today the root `tests/conftest.py` creates tables at session start, so even `make test-unit` needs a database.

**Scope.** In: move database fixtures to `tests/integration/conftest.py` and `tests/contract/conftest.py`; `make test-unit` runs with no database configured. Out: changing any test assertion.

**Acceptance criteria.** `TEST_DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:1/x make test-unit` passes; CI runs unit tests in a job without the Postgres service.

### B8. Test the README in CI (S)

**Why.** Teaches docs-as-code. The README's curl examples drifted from the API once already (wrong generate fields, wrong response shape).

**Scope.** In: a CI job that starts the stack with the README quickstart commands and runs every README `curl` block (extracted by a small script), checking status codes and key fields. Out: checking exact IDs and timestamps.

**Acceptance criteria.** Changing a field name in a README example makes CI fail with a message pointing at the README line.

### B9. OpenTelemetry tracing (M)

Already designed in [`docs/roadmap.md`](roadmap.md) item 2. Acceptance: with `APP_TRACING_ENABLED=true` and a local Jaeger, one estimate shows tokenization, pricing lookup and cost estimation as child spans; with it off, there is no overhead and no new dependency imported.

### B10. Shared rate limit for more than one replica (M)

Already designed in [`docs/roadmap.md`](roadmap.md) item 1. Acceptance: two app processes sharing one limiter allow `APP_RATE_LIMIT_PER_MINUTE` requests in total per key, not twice that.

---

## Part C: housekeeping

| Item | Acceptance criteria |
| :--- | :--- |
| Close or refresh the old open PRs #20 and #21 (`claude/*` branches); most of their content is covered by the December 2026 fix PRs | Each is closed with a comment linking the PR that replaced it, or rebased and reviewed |
| Delete merged and stale remote branches | Only `main` and open-PR branches remain |
| Silence the Starlette `httpx` deprecation warning in tests | `pytest` output has no warnings; test client choice documented |
| Pin the PostgreSQL image to the version CI tests against | `docker-compose.yml` and CI use the same major version |
