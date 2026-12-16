"""Async database access (SQLAlchemy 2.x + asyncpg).

Each process component (API app, worker) owns a `Database` instance built
from its settings — there is deliberately no module-level global engine, so
multiple apps in one process (and the test suite) never share a connection
pool across event loops.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from synkra_civic.shared.config import Settings


class Database:
    """Owns the async engine + session factory for one settings object."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self.engine: AsyncEngine | None = None
        self._session_factory: async_sessionmaker[AsyncSession] | None = None

    def init(self) -> None:
        if self.engine is None:
            self.engine = create_async_engine(self._settings.database_url, pool_pre_ping=True)
            self._session_factory = async_sessionmaker(self.engine, expire_on_commit=False)

    @property
    def session_factory(self) -> async_sessionmaker[AsyncSession]:
        if self._session_factory is None:
            raise RuntimeError("Database not initialised — call init() first.")
        return self._session_factory

    async def dispose(self) -> None:
        if self.engine is not None:
            await self.engine.dispose()
        self.engine = None
        self._session_factory = None


def get_session(database: Database) -> AsyncIterator[AsyncSession]:
    """Per-request session: one session for the whole request, closed after.

    Used as a FastAPI dependency via `Depends(lambda: get_session(database))`
    or wired directly from `app.state.database`.
    """

    async def _dependency() -> AsyncIterator[AsyncSession]:
        async with database.session_factory() as session:
            yield session

    return _dependency()


@asynccontextmanager
async def transaction(session: AsyncSession) -> AsyncIterator[AsyncSession]:
    """Run a block in one transaction; commit on success, roll back on error.

    Nested calls reuse the caller's transaction (the caller owns commit /
    rollback); a session without an active transaction gets one.
    """
    if session.in_transaction():
        yield session
        return
    async with session.begin():
        yield session


async def ping_db(session: AsyncSession) -> bool:
    """Cheap connectivity probe used by /health/ready."""
    await session.execute(text("SELECT 1"))
    return True
