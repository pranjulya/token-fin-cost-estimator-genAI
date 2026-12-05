"""Regression: a budget must never be stored with thresholds the policy rejects.

decide() requires 0 < warning <= critical <= 1 and raises ValueError otherwise.
The API used to accept warning_threshold=0 on create, and a PATCH of only one
threshold was not checked against the stored other one. The bad row was saved,
and every later estimate/generate for that scope failed with a 500.
"""

from __future__ import annotations

from tests.integration.test_estimate_flow import seed_price

BUDGET = {"scope_type": "TEAM", "period_type": "MONTHLY", "limit_amount": "10"}
ESTIMATE = {"provider": "openai", "model": "gpt-4o", "input": "hi", "expected_output_tokens": 1}


async def test_create_with_zero_warning_is_422(admin_client):
    resp = await admin_client.post(
        "/v1/budgets", json={**BUDGET, "scope_id": "zero-warn", "warning_threshold": "0"}
    )
    assert resp.status_code == 422, resp.text


async def test_patch_warning_above_stored_critical_is_422(client, admin_client, db_session):
    await seed_price(db_session)
    created = await admin_client.post("/v1/budgets", json={**BUDGET, "scope_id": "patch-warn"})
    bid = created.json()["id"]  # critical defaults to 0.90

    resp = await admin_client.patch(f"/v1/budgets/{bid}", json={"warning_threshold": "0.95"})
    assert resp.status_code == 422, resp.text

    # The budget is still usable.
    est = await client.post("/v1/cost/estimate", json={**ESTIMATE, "team_id": "patch-warn"})
    assert est.status_code == 200, est.text


async def test_patch_critical_below_stored_warning_is_422(admin_client):
    created = await admin_client.post("/v1/budgets", json={**BUDGET, "scope_id": "patch-crit"})
    bid = created.json()["id"]  # warning defaults to 0.70

    resp = await admin_client.patch(f"/v1/budgets/{bid}", json={"critical_threshold": "0.5"})
    assert resp.status_code == 422, resp.text


async def test_valid_single_threshold_patch_still_works(admin_client):
    created = await admin_client.post("/v1/budgets", json={**BUDGET, "scope_id": "patch-ok"})
    bid = created.json()["id"]
    resp = await admin_client.patch(f"/v1/budgets/{bid}", json={"warning_threshold": "0.8"})
    assert resp.status_code == 200, resp.text
