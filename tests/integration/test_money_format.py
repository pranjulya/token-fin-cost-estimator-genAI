"""Regression: money reaches JSON as a plain fixed-point string, never "1E+1"."""

from __future__ import annotations

from tests.integration.test_estimate_flow import seed_price


async def test_round_cost_is_fixed_point_string(client, db_session):
    """1,000,000 output tokens at $10/M is exactly $10: the API used to say "1E+1"."""
    await seed_price(db_session)
    resp = await client.post(
        "/v1/cost/estimate",
        json={
            "provider": "openai",
            "model": "gpt-4o",
            "input": "",
            "expected_output_tokens": 1_000_000,
        },
    )
    assert resp.status_code == 200
    assert resp.json()["estimated_output_cost"] == "10"
    assert resp.json()["estimated_total_cost"] == "10"
