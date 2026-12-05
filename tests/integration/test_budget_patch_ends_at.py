"""Regression: PATCH /v1/budgets/{id} must not clear ends_at when it is omitted.

The route always passed body.ends_at (None when omitted) and the repository
always writes ends_at, so changing only the limit turned a windowed budget into
an open-ended one. Sending "ends_at": null explicitly still clears it.
"""

from __future__ import annotations

BUDGET = {
    "scope_type": "TEAM",
    "scope_id": "windowed-team",
    "period_type": "MONTHLY",
    "limit_amount": "10",
    "starts_at": "2026-01-01T00:00:00Z",
    "ends_at": "2027-01-01T00:00:00Z",
}


async def test_patch_without_ends_at_keeps_it(admin_client):
    created = await admin_client.post("/v1/budgets", json=BUDGET)
    assert created.status_code == 201, created.text
    bid = created.json()["id"]

    resp = await admin_client.patch(f"/v1/budgets/{bid}", json={"limit_amount": "20"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["limit_amount"] in ("20", "20.0000000000")
    assert resp.json()["ends_at"] is not None
    assert resp.json()["ends_at"].startswith("2027-01-01")


async def test_patch_with_explicit_null_clears_ends_at(admin_client):
    created = await admin_client.post("/v1/budgets", json={**BUDGET, "scope_id": "clear-me"})
    bid = created.json()["id"]

    resp = await admin_client.patch(f"/v1/budgets/{bid}", json={"ends_at": None})
    assert resp.status_code == 200, resp.text
    assert resp.json()["ends_at"] is None
