# Cost model: tokens, prices and money

This note explains how the service turns a prompt into a dollar amount, and how it compares that guess with the bill afterwards. Read it next to the code. Every rule below links to the file that implements it and the test that proves it.

```mermaid
flowchart LR
    P[prompt text] -->|ModelTokenCounter| T[input tokens]
    E[expected / max output tokens] --> C
    T --> C[CostCalculator]
    R[(model_pricing<br/>per 1M tokens)] -->|PricingRepository.get_effective| C
    C --> B[CostBreakdown<br/>input + cached + output]
    B -->|estimate| API[/v1/cost/estimate/]
    B -->|reserve| G[/v1/generate/]
    U[provider usage<br/>prompt, cached, completion] -->|UsageService| A[actual cost]
    A --> V[ReconciliationService<br/>variance vs estimate]
```

## 1. Counting tokens

LLM providers bill by **token**, a chunk of text produced by the model's byte-pair-encoding (BPE) tokenizer, not by characters or words.

| Situation | What the service does | Code |
| :--- | :--- | :--- |
| Model known to tiktoken (`gpt-4o`, `gpt-4o-mini`, `gpt-4-turbo`, `o1-mini`, ...) | Exact BPE count with that model's encoding (`gpt-4o` uses `o200k_base`) | `ModelTokenCounter` in `src/app/providers/tokenizers/openai_tokenizer.py` |
| Model unknown to tiktoken (`custom-llama-9000`) | Heuristic: about 4 characters per token, rounded up | `HeuristicTokenCounter` (same file) |
| tiktoken cannot download its encoding file (offline laptop, locked-down container) | Heuristic, logs `tiktoken_unavailable_using_heuristic`, retries the download after 60 s | `ModelTokenCounter` |
| Empty input | `0` tokens | both counters |

tiktoken downloads each encoding file (about 2 MB) the first time it is used and caches it. After that, counting works offline.

**What the estimate does not count.** The Chat Completions API wraps your text in a message (`{"role": "user", "content": ...}`), which adds a few tokens of overhead per message. So `prompt_tokens` in the real bill is usually a little higher than the estimate. Output tokens cannot be counted before the call: the caller supplies `expected_output_tokens` (estimate) or `max_output_tokens` (generate), and the service treats that number as the ceiling.

Tests: `tests/unit/test_tokenizer.py`, `tests/integration/test_estimate_flow.py::TestEstimateUsesRealTokenizer`.

## 2. Prices

Prices live in the `model_pricing` table, **per 1 million tokens, in USD**, with three rates per model:

| Column | Meaning |
| :--- | :--- |
| `input_price_per_million` | normal prompt tokens |
| `cached_input_price_per_million` | prompt tokens the provider served from its prompt cache (cheaper). `NULL` = no discounted rate |
| `output_price_per_million` | generated tokens |

Rows are **versioned**. Adding a new price for the same model inserts a row with `version + 1`, and old rows are never changed. Each usage row stores the `pricing_version` it was charged with, so a price change never rewrites history ([ADR-005](adr/ADR-005-pricing-version-on-usage.md)). A price applies only between `effective_from` and `effective_to`. If no row covers today, the lookup fails closed with `404 MODEL_PRICING_NOT_FOUND`.

`make setup` seeds four OpenAI models from `scripts/seed_pricing.py` with `gpt-4o` at $2.50 input, $1.25 cached and $10.00 output per 1M tokens. **These are sample prices for learning, not a live price list.** Check the provider's pricing page and add current rates with `POST /v1/models/pricing` (admin key) before you trust a number.

Code: `src/app/repositories/pricing_repository.py`, `src/app/providers/pricing/`. Tests: `tests/integration/test_pricing_repo.py`.

## 3. The formula

```
input_cost  = input_tokens        × input_price_per_million  / 1,000,000
cached_cost = cached_input_tokens × cached_rate              / 1,000,000
output_cost = output_tokens       × output_price_per_million / 1,000,000
total       = input_cost + cached_cost + output_cost
```

`cached_rate` is `cached_input_price_per_million`. When a model has no discounted rate, it falls back to the input rate: cached tokens are never free.

Code: `src/app/services/cost_calculator.py` (pure function, no I/O). Tests: `tests/unit/test_cost_calculator.py`.

### Worked example 1: an estimate

`POST /v1/cost/estimate` for `gpt-4o`, input `"Analyze quarterly cloud spend and generate executive summary."`, `expected_output_tokens: 500`:

| Step | Value |
| :--- | :--- |
| Input tokens (tiktoken, `o200k_base`) | 9 |
| Input cost | 9 × $2.50 / 1,000,000 = **$0.0000225** |
| Output cost | 500 × $10.00 / 1,000,000 = **$0.005** |
| Total | **$0.0050225** |

```json
{
  "estimated_input_tokens": 9,
  "estimated_output_tokens": 500,
  "estimated_input_cost": "0.0000225",
  "estimated_cached_input_cost": "0",
  "estimated_output_cost": "0.005",
  "estimated_total_cost": "0.0050225",
  "currency": "USD",
  "pricing_version": 1,
  "budget": { "status": "ALLOW", "remaining_before_request": "10", "remaining_after_estimate": "9.9949775" }
}
```

Output tokens dominate. Asking for 500 output tokens costs over 200 times more than the 9-token prompt, which is why budgets reserve against `max_output_tokens`.

### Worked example 2: the real bill and the variance

Afterwards, the provider reports `prompt_tokens: 1000` (of which `cached_tokens: 100`) and `completion_tokens: 400`. The estimate was $0.0075.

| Part | Tokens | Rate per 1M | Cost |
| :--- | ---: | ---: | ---: |
| Uncached input | 1000 − 100 = 900 | $2.50 | $0.00225 |
| Cached input | 100 | $1.25 | $0.000125 |
| Output | 400 | $10.00 | $0.004 |
| **Actual total** | | | **$0.006375** |

`variance_amount = actual − estimated = −0.001125` and `variance_percent = −0.001125 / 0.0075 × 100 = −15 %`, so the estimate was 15 % high.

Code: `src/app/services/usage_service.py`, `src/app/services/reconciliation_service.py`. Tests: `tests/integration/test_usage.py::TestUsageLedger::test_create_usage` (exactly this example), `tests/integration/test_usage.py::TestUsageLedger::test_idempotent_same_request_id`, `tests/unit/test_reconciliation.py`.

## 4. Cached tokens: who subtracts what

OpenAI's `prompt_tokens` **includes** `prompt_tokens_details.cached_tokens`. Don't bill those tokens twice.

- **`POST /v1/generate`** reads the provider's usage and does the split for you: `actual_input_tokens = prompt_tokens − cached_tokens` (`src/app/services/generation_service.py`).
- **`POST /v1/usage`** (you report usage yourself) expects `actual_input_tokens` to be the **uncached** part only, plus `cached_input_tokens` separately, as in example 2. If you send `prompt_tokens` as `actual_input_tokens` *and* `cached_tokens` as `cached_input_tokens`, the cached tokens are billed twice.

## 5. Money rules

| Rule | Why | Where |
| :--- | :--- | :--- |
| Every amount is a Python `Decimal`, never a `float` | `0.1 + 0.2 != 0.3` in binary floating point; tiny per-request costs summed millions of times would drift | `src/app/utils/money.py`, [ADR-001](adr/ADR-001-decimal-money.md) |
| Stored as `NUMERIC(20, 10)` | Exact, 10 decimal places, up to 9,999,999,999.9999999999 | `src/app/db/models/` |
| No rounding to cents in the money path | $0.0000225 rounded to cents is $0.00. `quantize()` exists for display only | `utils/money.py` |
| JSON money is a **string** in fixed-point form (`"10"`, `"0.0000225"`), never `1E+1` | Floats lose precision; strings round-trip exactly | `Money` in `src/app/schemas/common.py` |
| Money inputs must be numeric and below 10,000,000,000 | Anything else is a `422`, not a database error | `MoneyIn` in `src/app/schemas/common.py` |
| `variance_percent` is capped at 9,999,999,999 | A near-zero estimate would overflow the column | `src/app/services/reconciliation_service.py` |

Tests: `tests/unit/test_money.py`, `tests/integration/test_money_format.py`, `tests/integration/test_money_input_validation.py`.

## 6. Edge cases

| Input | Result |
| :--- | :--- |
| `"input": ""` | 0 input tokens, cost of output only |
| Input longer than `APP_MAX_PROMPT_CHARS` (default 200,000 characters) | `422 VALIDATION_ERROR` |
| `expected_output_tokens` above `APP_MAX_EXPECTED_OUTPUT_TOKENS` (default 1,000,000) | `422 VALIDATION_ERROR` |
| Model with no pricing row, or none effective today | `404 MODEL_PRICING_NOT_FOUND` |
| Model tiktoken does not know, but priced | Heuristic token count, normal pricing |
| Provider answers with a dated snapshot (`gpt-4o-2024-08-06`) | Priced as the model you requested (`gpt-4o`) |
| Same `request_id` sent to `/v1/usage` twice | The first record is returned; spend is not counted twice |

## Exercises

1. Estimate the same prompt with `gpt-4o-mini` (already seeded). Why is the token count identical but the cost about 16× lower?
2. Estimate a 2,000-word prompt with `gpt-4o` and with `custom-llama-9000` (after adding a price for it). How far off is the 4-characters heuristic?
3. Change the seeded output price and send the same usage again with a new `request_id`. Why does the old usage row keep its old cost?
