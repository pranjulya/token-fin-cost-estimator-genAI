"""Regression: budget windows sent without a UTC offset must not 500.

The overlap check compares stored (timezone-aware) windows with the new one in
Python. A request with "2026-03-01T00:00:00" (no offset) next to a stored
window raised "can't compare offset-naive and offset-aware datetimes" -> 500.
Naive datetimes are now read as UTC.
"""

from __future__ import annotations

BUDGET = {
    "scope_type": "TEAM",
    "scope_id": "tz-team",
    "period_type": "MONTHLY",
    "limit_amount": "10",
}


async def test_naive_window_next_to_aware_window(admin_client):
    first = await admin_client.post(
        "/v1/budgets",
        json={**BUDGET, "starts_at": "2026-01-01T00:00:00Z", "ends_at": "2026-02-01T00:00:00Z"},
    )
    assert first.status_code == 201, first.text

    second = await admin_client.post(
        "/v1/budgets",
        json={**BUDGET, "starts_at": "2026-03-01T00:00:00", "ends_at": "2026-04-01T00:00:00"},
    )
    assert second.status_code == 201, second.text
    assert second.json()["starts_at"].startswith("2026-03-01T00:00:00")


async def test_naive_window_overlapping_is_still_rejected(admin_client):
    first = await admin_client.post(
        "/v1/budgets",
        json={**BUDGET, "starts_at": "2026-01-01T00:00:00Z", "ends_at": "2026-02-01T00:00:00Z"},
    )
    assert first.status_code == 201, first.text
    overlapping = await admin_client.post(
        "/v1/budgets",
        json={**BUDGET, "starts_at": "2026-01-15T00:00:00", "ends_at": "2026-03-01T00:00:00"},
    )
    assert 400 <= overlapping.status_code < 500, overlapping.text
