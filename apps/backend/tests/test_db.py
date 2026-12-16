"""Database plumbing: engine, per-request session, transaction helper.

Commit/rollback semantics are proven with *separate* sessions: writes from
one session must be visible to another only after a real commit. The
scratch tables are created via the migration-role database — the app role
deliberately cannot create tables (no CREATE on the schema).
"""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from synkra_civic.shared.db import transaction


@pytest.fixture
async def migration_session(migration_database) -> AsyncSession:
    async with migration_database.session_factory() as s:
        yield s


async def _setup_table(database) -> None:
    async with database.session_factory() as s:
        await s.execute(text("CREATE TABLE IF NOT EXISTS scratch_persist (id int primary key)"))
        await s.commit()


async def _teardown_table(database) -> None:
    async with database.session_factory() as s:
        await s.execute(text("DROP TABLE IF EXISTS scratch_persist"))
        await s.commit()


async def _count(database) -> int:
    async with database.session_factory() as s:
        return (await s.execute(text("SELECT count(*) FROM scratch_persist"))).scalar_one()


async def test_ping_db(app_env) -> None:
    async with app_env.database.session_factory() as s:
        await s.execute(text("SELECT 1"))  # no exception == reachable


async def test_transaction_commits_on_success(migration_database) -> None:
    await _setup_table(migration_database)
    try:
        async with migration_database.session_factory() as writer, transaction(writer):
            await writer.execute(text("INSERT INTO scratch_persist (id) VALUES (1)"))
        assert await _count(migration_database) == 1  # visible to another session after commit
    finally:
        await _teardown_table(migration_database)


async def test_transaction_rolls_back_on_error(migration_database) -> None:
    await _setup_table(migration_database)
    try:
        with pytest.raises(RuntimeError):
            async with migration_database.session_factory() as writer, transaction(writer):
                await writer.execute(text("INSERT INTO scratch_persist (id) VALUES (2)"))
                raise RuntimeError("boom")
        assert await _count(migration_database) == 0  # the insert never committed
    finally:
        await _teardown_table(migration_database)


async def test_transaction_reuses_callers_transaction(migration_session) -> None:
    # When the caller is already inside a transaction, the helper must not
    # commit mid-way — the caller owns the outcome.
    await migration_session.execute(
        text("CREATE TEMP TABLE scratch_nested (id int) ON COMMIT DROP")
    )
    async with transaction(migration_session):
        await migration_session.execute(text("INSERT INTO scratch_nested (id) VALUES (7)"))
        result = await migration_session.execute(text("SELECT count(*) FROM scratch_nested"))
        assert result.scalar_one() == 1  # visible inside the same transaction
