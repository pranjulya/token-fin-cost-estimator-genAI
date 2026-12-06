"""Create the dev and test databases if they do not exist yet (idempotent).

Replaces the old `psql -d postgres ...` lines in the Makefile, so `make setup`
and `make test` work without the psql client and against any Postgres the URLs
point at (Docker Compose, Homebrew, apt, a cloud instance).

Reads:
    APP_DATABASE_URL   dev database   (default from app settings / .env)
    TEST_DATABASE_URL  test database  (default: <dev database name>_test)

Usage:
    uv run python scripts/create_databases.py
"""

from __future__ import annotations

import os
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import OperationalError

from app.core.config import get_settings


def resolve_test_database_url(dev_url: str) -> str:
    """TEST_DATABASE_URL if set, else the dev URL with "_test" appended to the name."""
    explicit = os.environ.get("TEST_DATABASE_URL")
    if explicit:
        return explicit
    parsed = make_url(dev_url)
    return parsed.set(database=f"{parsed.database}_test").render_as_string(hide_password=False)


def ensure_database(url: str | URL) -> bool:
    """CREATE DATABASE for ``url`` if missing. Returns True when it was created."""
    parsed = make_url(url)
    name = parsed.database
    if not name:
        raise ValueError(f"no database name in {parsed.render_as_string()}")
    admin = create_engine(parsed.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            exists = conn.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": name}
            )
            if exists:
                return False
            # Identifiers cannot be bound parameters; the name comes from your
            # own configuration and is double-quoted.
            conn.execute(text(f'CREATE DATABASE "{name}"'))
            return True
    finally:
        admin.dispose()


def main() -> int:
    dev_url = get_settings().database_url
    for label, url in (("dev", dev_url), ("test", resolve_test_database_url(dev_url))):
        safe = make_url(url).render_as_string(hide_password=True)
        try:
            created = ensure_database(url)
        except OperationalError as exc:
            print(f"Could not reach Postgres for the {label} database ({safe}).", file=sys.stderr)
            print(
                "Is Postgres running? With Docker: `make db-up`. Otherwise check "
                "APP_DATABASE_URL / TEST_DATABASE_URL in .env.",
                file=sys.stderr,
            )
            print(f"Details: {exc.orig}", file=sys.stderr)
            return 1
        print(f"{label} database {make_url(url).database}: {'created' if created else 'exists'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
