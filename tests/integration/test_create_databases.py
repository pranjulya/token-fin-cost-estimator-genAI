"""Regression: `make setup` / `make test` must not need the psql client.

The Makefile created databases with `psql -d postgres ...`, which fails when
Postgres runs in Docker (no local psql) or needs a password/user from the URL.
scripts/create_databases.py does it through SQLAlchemy using the configured URLs.
"""

from __future__ import annotations

import os

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from scripts.create_databases import ensure_database, resolve_test_database_url


def _drop(url) -> None:
    admin = create_engine(make_url(url).set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{make_url(url).database}"'))
    admin.dispose()


def test_ensure_database_creates_once():
    url = make_url(os.environ["APP_DATABASE_URL"]).set(database="tce_create_db_check")
    _drop(url)
    try:
        assert ensure_database(url) is True
        assert ensure_database(url) is False  # idempotent
    finally:
        _drop(url)


def test_test_database_defaults_to_dev_name_plus_test(monkeypatch):
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    url = resolve_test_database_url("postgresql+psycopg://u:p@db:5432/token_cost_estimator")
    assert url == "postgresql+psycopg://u:p@db:5432/token_cost_estimator_test"
