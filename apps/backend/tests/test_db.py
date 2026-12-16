"""Database plumbing: engine, per-request session, transaction helper.

Commit/rollback semantics are proven with *separate* sessions: writes from
one session must be visible to another only after a real commit.
"""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from synkra_civic.shared.db import transaction


@pytest.fixture
async def session(app_env) -> AsyncSession:
    """A session from the app's own Database (same loop, same pool)."""
    async with app_env.database.session_factory() as s:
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


async def test_ping_db(session: AsyncSession) -> None:
    await session.execute(text("SELECT 1"))  # no exception == reachable


async def test_transaction_commits_on_success(app_env) -> None:
    await _setup_table(app_env.database)
    try:
        async with app_env.database.session_factory() as writer, transaction(writer):
            await writer.execute(text("INSERT INTO scratch_persist (id) VALUES (1)"))
        assert await _count(app_env.database) == 1  # visible to another session after commit
    finally:
        await _teardown_table(app_env.database)


async def test_transaction_rolls_back_on_error(app_env) -> None:
    await _setup_table(app_env.database)
    try:
        with pytest.raises(RuntimeError):
            async with app_env.database.session_factory() as writer, transaction(writer):
                await writer.execute(text("INSERT INTO scratch_persist (id) VALUES (2)"))
                raise RuntimeError("boom")
        assert await _count(app_env.database) == 0  # the insert never committed
    finally:
        await _teardown_table(app_env.database)


async def test_transaction_reuses_callers_transaction(session: AsyncSession) -> None:
    # When the caller is already inside a transaction, the helper must not
    # commit mid-way — the caller owns the outcome.
    await session.execute(text("CREATE TEMP TABLE scratch_nested (id int) ON COMMIT DROP"))
    async with transaction(session):
        await session.execute(text("INSERT INTO scratch_nested (id) VALUES (7)"))
        result = await session.execute(text("SELECT count(*) FROM scratch_nested"))
        assert result.scalar_one() == 1  # visible inside the same transaction
