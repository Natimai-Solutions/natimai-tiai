"""Pytest fixtures.

Unit tests (security, permissions, fingerprint) need no database.

API tests use a real Postgres test database — set ``TIAI_TEST_DATABASE_URL``
(e.g. postgresql+psycopg://tiai:tiai@localhost:5432/tiai_test). Without it the
DB fixtures skip, so ``pytest`` stays green locally without a database.

A skip is the wrong answer where the database is *supposed* to be there: a CI
whose variable went missing would report two thirds of the suite as skipped and
the run as green. ``TIAI_REQUIRE_TEST_DB=1`` (set by the CI workflow) turns the
missing variable into an error before the first test runs.
"""

import asyncio
import os
import sys

import pytest_asyncio

# psycopg's async driver cannot run on Windows' default ProactorEventLoop.
# Use the selector loop there (no-op on Linux/CI).
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

# A long-enough key avoids PyJWT's HMAC key-length warning in tests (set before
# app.core.config is imported). Real deployments override SECRET_KEY via env.
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-for-production-0123456789")
# The code defaults to production, whose guard refuses the placeholder secrets
# the tests run with.
os.environ.setdefault("ENVIRONMENT", "local")

TEST_DATABASE_URL = os.getenv("TIAI_TEST_DATABASE_URL")
REQUIRE_TEST_DB = os.getenv("TIAI_REQUIRE_TEST_DB", "").lower() in {"1", "true", "yes"}


def pytest_configure(config) -> None:
    """Refuse to run a suite that would silently skip its database tests."""
    import pytest

    if REQUIRE_TEST_DB and not TEST_DATABASE_URL:
        raise pytest.UsageError(
            "TIAI_REQUIRE_TEST_DB is set but TIAI_TEST_DATABASE_URL is not: "
            "the DB-backed tests would be skipped, not run."
        )


# What the schema of the test database looked like when this process last
# built it; ``None`` until the first DB-backed test.
_schema_fingerprint: str | None = None

# Everything a test can change about the schema: columns (type, nullability,
# default), indexes, constraints, enum labels. One catalogue query, a few
# milliseconds.
_SCHEMA_FINGERPRINT_SQL = """
SELECT md5(coalesce(string_agg(d, E'\\n' ORDER BY d), '')) FROM (
    SELECT c.relname || '.' || a.attname || ':'
           || format_type(a.atttypid, a.atttypmod) || ':' || a.attnotnull || ':'
           || coalesce(pg_get_expr(ad.adbin, ad.adrelid), '') AS d
    FROM pg_attribute a
    JOIN pg_class c ON c.oid = a.attrelid
    LEFT JOIN pg_attrdef ad ON ad.adrelid = a.attrelid AND ad.adnum = a.attnum
    WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'
      AND a.attnum > 0 AND NOT a.attisdropped
    UNION ALL
    SELECT indexdef FROM pg_indexes WHERE schemaname = 'public'
    UNION ALL
    SELECT conrelid::regclass || ':' || conname || ':' || pg_get_constraintdef(oid)
    FROM pg_constraint WHERE connamespace = 'public'::regnamespace
    UNION ALL
    SELECT t.typname || ':' || e.enumsortorder || ':' || e.enumlabel
    FROM pg_enum e JOIN pg_type t ON t.oid = e.enumtypid
    WHERE t.typnamespace = 'public'::regnamespace
) AS s
"""

# The tables holding anything, live rows or dead: a table is zero bytes on
# disk only as long as nothing was ever written to it since its last TRUNCATE.
_WRITTEN_TABLES_SQL = """
SELECT c.relname FROM pg_class c
WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'
  AND pg_relation_size(c.oid) > 0
"""


@pytest_asyncio.fixture
async def engine():
    """The models' schema on the test database, empty, for each test.

    The schema is built once per run, then each test only empties the tables:
    dropping and recreating them for every test was a third of the suite's
    duration. A test that changes the schema (the migration tests run a
    downgrade and an upgrade) needs no cleanup of its own: the next test sees
    that the schema is no longer the one this process built, and rebuilds it.
    """
    import pytest

    if not TEST_DATABASE_URL:
        pytest.skip("set TIAI_TEST_DATABASE_URL to run DB-backed tests")

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlmodel import SQLModel

    import app.features.models  # noqa: F401  (populate SQLModel.metadata)

    global _schema_fingerprint

    eng = create_async_engine(TEST_DATABASE_URL)
    async with eng.begin() as conn:
        fingerprint = (await conn.execute(text(_SCHEMA_FINGERPRINT_SQL))).scalar_one()
        if _schema_fingerprint is None or fingerprint != _schema_fingerprint:
            await conn.run_sync(SQLModel.metadata.drop_all)
            await conn.run_sync(SQLModel.metadata.create_all)
            _schema_fingerprint = (
                await conn.execute(text(_SCHEMA_FINGERPRINT_SQL))
            ).scalar_one()
        else:
            # Only the tables the previous test wrote to: truncating all of
            # them, most of them empty, costs ~150 ms a test. CASCADE takes
            # along the tables holding a foreign key to these, empty or not.
            written = (await conn.execute(text(_WRITTEN_TABLES_SQL))).scalars().all()
            if written:
                tables = ", ".join(f'"{name}"' for name in written)
                await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def client(engine):
    """Async HTTP client bound to the app, backed by the test database."""
    from httpx import ASGITransport, AsyncClient
    from sqlmodel.ext.asyncio.session import AsyncSession

    from app.core.db import get_db
    from app.main import app

    async def override_get_db():
        async with AsyncSession(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


# A bcrypt hash at the lowest cost the algorithm allows, of 32 random bytes
# nobody kept: what ``security.DUMMY_PASSWORD_HASH`` is in production, at the
# cost the tests hash with.
_CHEAP_DUMMY_PASSWORD_HASH = (
    "$2b$04$4Ri6s.r0HDULrBirMHh0d.MgdiGdmpInISJOLSgbMTfcur5mY2jAy"
)


@pytest_asyncio.fixture(autouse=True)
def _cheap_password_hashes(request, monkeypatch):
    """Hash and check passwords at bcrypt's lowest cost.

    At the production cost each account created and each login is ~250 ms of
    CPU, and nearly every API test does both: more than half of the suite's
    duration, spent on a property no test but the ones marked
    ``real_password_cost`` looks at. The hash checked when there is no account
    follows, so that both paths of a refused login still cost the same.
    """
    if request.node.get_closest_marker("real_password_cost"):
        yield
        return

    from app.core import security

    monkeypatch.setattr(security, "BCRYPT_ROUNDS", 4)
    monkeypatch.setattr(security, "DUMMY_PASSWORD_HASH", _CHEAP_DUMMY_PASSWORD_HASH)
    yield


@pytest_asyncio.fixture(autouse=True)
def _fresh_rate_limits():
    """Forget rate-limit state between tests.

    The limiters are process-global, and every API test logs in from the same
    test client IP: without this, the login budget (10 per 5 min) runs out ten
    tests into the suite and everything after fails 429.
    """
    from app.core import ratelimit

    ratelimit.reset_all()
    yield


@pytest_asyncio.fixture(autouse=True)
def _fresh_email_settings():
    """Forget the mail settings the last test left in this process.

    ``queue_email`` reads the process's last resolution of the e-mail policy;
    each test starts from an empty ``app_settings``, so a resolution kept
    from the previous one would decide whether this one's mail is queued.
    """
    from app.features.setting import email_policy

    email_policy.forget()
    yield
    email_policy.forget()


@pytest_asyncio.fixture(autouse=True)
def _packages_in_tmp(tmp_path, monkeypatch):
    """Keep the package and attachment stores of every test under its own
    ``tmp_path``.

    Any agent download reaches the store, which creates its directory on
    first use: left at the default (``/data/packages``), a test that only
    asks for a missing file writes on the host when run as root, and fails
    on a machine where ``/data`` cannot be created — CI's runner.
    """
    from app.core.config import settings

    monkeypatch.setattr(settings, "PACKAGES_DIR", str(tmp_path / "packages"))
    # The same for the attachments of the journal (C11): their store reads
    # the setting at each call.
    monkeypatch.setattr(settings, "ATTACHMENTS_DIR", str(tmp_path / "attachments"))
    yield


@pytest_asyncio.fixture
async def db_session(engine):
    """Direct session on the test database (for asserting persisted state)."""
    from sqlmodel.ext.asyncio.session import AsyncSession

    async with AsyncSession(engine) as session:
        yield session
