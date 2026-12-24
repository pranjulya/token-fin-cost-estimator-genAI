"""Regression: bad money input must be a 422, never a 500.

Two holes used to turn a client mistake into a server error:

* a non-numeric string ("abc") made Decimal() raise InvalidOperation, which is
  not a ValueError, so pydantic did not turn it into a validation error and the
  generic handler answered 500 INTERNAL_ERROR;
* Money accepted values up to 1e15, but every money column is NUMERIC(20, 10)
  (at most 10 digits before the point), so a budget limit of 1e12 reached
  Postgres and failed with "numeric field overflow" -> 500 DATABASE_ERROR.
"""

from __future__ import annotations

import pytest

from tests.integration.test_usage import PAYLOAD, seed_price


@pytest.mark.parametrize("bad", ["abc", "", "1,000"])
async def test_non_numeric_estimated_cost_is_422(client, db_session, bad):
    await seed_price(db_session)
    resp = await client.post("/v1/usage", json={**PAYLOAD, "estimated_cost": bad})
    assert resp.status_code == 422, resp.text


async def test_non_numeric_price_is_422(admin_client):
    resp = await admin_client.post(
        "/v1/models/pricing",
        json={
            "provider": "openai",
            "model": "gpt-x",
            "input_price_per_million": "abc",
            "output_price_per_million": "1",
        },
    )
    assert resp.status_code == 422, resp.text


async def test_budget_limit_larger_than_column_is_422(admin_client):
    resp = await admin_client.post(
        "/v1/budgets",
        json={
            "scope_type": "TEAM",
            "scope_id": "big-spender",
            "period_type": "MONTHLY",
            "limit_amount": "1000000000000",
        },
    )
    assert resp.status_code == 422, resp.text


async def test_largest_storable_budget_limit_is_accepted(admin_client):
    resp = await admin_client.post(
        "/v1/budgets",
        json={
            "scope_type": "TEAM",
            "scope_id": "max-spender",
            "period_type": "MONTHLY",
            "limit_amount": "9999999999.99",
        },
    )
    assert resp.status_code == 201, resp.text
