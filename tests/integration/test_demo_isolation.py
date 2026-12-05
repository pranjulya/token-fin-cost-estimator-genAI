"""Regression: `make demo` must never touch the database the app is configured for.

scripts/demo.py used to drop and recreate every table in APP_DATABASE_URL, which
is the developer's own database. Following the README (make setup -> make run ->
make demo) wiped the seeded pricing (gpt-4o-mini, gpt-4-turbo, o1-mini) and any
budgets and usage the student had created. The demo now runs in a separate
"<name>_demo" database.
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from app.db.models import ModelPricing
from app.repositories.pricing_repository import PricingRepository

REPO_ROOT = Path(__file__).resolve().parents[2]


async def test_demo_leaves_configured_database_untouched(db_session):
    await PricingRepository(db_session).create(
        provider="openai",
        model="students-own-model",
        input_per_million=Decimal("1"),
        output_per_million=Decimal("2"),
        effective_from=date.today(),
    )
    await db_session.commit()

    env = {**os.environ, "APP_DATABASE_URL": os.environ["APP_DATABASE_URL"]}
    env.pop("APP_API_KEYS", None)
    env.pop("APP_ADMIN_API_KEYS", None)
    result = subprocess.run(  # noqa: S603  (fixed argv, no shell)
        [sys.executable, "scripts/demo.py"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    assert "Demo complete" in result.stdout

    db_session.expire_all()
    row = await db_session.scalar(
        select(ModelPricing).where(ModelPricing.model == "students-own-model")
    )
    assert row is not None, "demo wiped the configured database"
