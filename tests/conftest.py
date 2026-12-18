"""Shared fixtures for integration tests.

Point the app at the dedicated test database BEFORE importing any app module
(the async engine is created at import time). Tables are truncated before
each test so tests are isolated.
"""

from __future__ import annotations

import os

# Always point at the dedicated test database (never a dev DB from .env: the
# session fixture drops all tables on teardown). CI supplies credentials via
# TEST_DATABASE_URL; the default relies on local passwordless (trust) auth.
os.environ["APP_DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://localhost:5432/token_cost_estimator_test",
)
# Phase 17: default API keys for the test suite. Existing integration tests
# authenticate as the user key; tests needing admin use the admin key explicitly.
os.environ["APP_API_KEYS"] = "test-user-key"
os.environ["APP_ADMIN_API_KEYS"] = "test-admin-key"
os.environ["APP_RATE_LIMIT_PER_MINUTE"] = "1000"
os.environ["APP_RATE_LIMIT_GENERATE_PER_MINUTE"] = "1000"

import functools  # noqa: E402

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.db import models  # noqa: E402, F401  (register tables)
from app.db.base import Base  # noqa: E402
from app.db.session import async_engine  # noqa: E402
from app.main import app  # noqa: E402


@functools.cache
def _tiktoken_encodings_available() -> bool:
    """True when tiktoken can load gpt-4o's BPE file (cached, or downloadable).

    tiktoken downloads its encoding files on first use. On an offline laptop or a
    locked-down network (classroom, corporate proxy) that download fails, the app
    falls back to the heuristic counter, and tests that compare against real
    tiktoken counts cannot run.
    """
    try:
        import tiktoken

        tiktoken.encoding_for_model("gpt-4o")
    except Exception:
        return False
    return True


def pytest_collection_modifyitems(config, items):
    """Skip ``@pytest.mark.tiktoken`` tests when the encoding files are unavailable.

    Set ``REQUIRE_TIKTOKEN=1`` (CI does) to fail instead of skipping, so a broken
    tokenizer can never hide behind a skip.
    """
    marked = [item for item in items if item.get_closest_marker("tiktoken")]
    if not marked or _tiktoken_encodings_available():
        return
    if os.environ.get("REQUIRE_TIKTOKEN") == "1":
        raise pytest.UsageError(
            "REQUIRE_TIKTOKEN=1 but tiktoken could not load its encoding files "
            "(no internet access to openaipublic.blob.core.windows.net?)"
        )
    skip = pytest.mark.skip(
        reason="tiktoken encoding files unavailable (offline?); run once with internet access"
    )
    for item in marked:
        item.add_marker(skip)


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _create_tables():
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture(autouse=True)
async def _clean_tables(_create_tables):
    async with async_engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            await conn.execute(table.delete())
    yield


@pytest_asyncio.fixture(autouse=True)
async def _clear_log_contextvars():
    """Clear structlog contextvars before/after each test (Phase 16 middleware)."""
    import structlog

    structlog.contextvars.clear_contextvars()
    yield
    structlog.contextvars.clear_contextvars()


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://testserver", headers={"X-API-Key": "test-user-key"}
    ) as c:
        yield c


@pytest_asyncio.fixture
async def admin_client():
    """Client authenticated with the admin API key (Phase 17)."""
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://testserver", headers={"X-API-Key": "test-admin-key"}
    ) as c:
        yield c


# Async session factory usable directly by repository-level tests.
from sqlalchemy.ext.asyncio import async_sessionmaker as _asm  # noqa: E402

from app.db.session import async_engine as _engine  # noqa: E402

session_factory = _asm(_engine, expire_on_commit=False)


@pytest_asyncio.fixture
async def db_session():
    async with session_factory() as session:
        yield session
