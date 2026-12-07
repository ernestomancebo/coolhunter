"""The QuotaStore port on SQLite: one row of counts per period, nothing else."""

import logging
from pathlib import Path

from sqlalchemy import Column, Integer, MetaData, String, Table, event, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from coolhunter_api.infrastructure.errors import to_upstream
from coolhunter_api.platform.errors import UpstreamError

logger = logging.getLogger(__name__)

_metadata = MetaData()
_quota = Table(
    "quota",
    _metadata,
    Column("period", String, primary_key=True),
    Column("used", Integer, nullable=False),
)


def _pragmas(dbapi_connection, _record) -> None:
    cursor = dbapi_connection.cursor()
    # busy_timeout first: switching to WAL needs a lock, and several workers
    # opening a fresh file at once must wait for it instead of failing.
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()


class SqliteQuotaStore:
    """Capped counters per period. The file holds period counts only, never photo data."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._engine: AsyncEngine | None = None

    async def start(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        engine = create_async_engine(f"sqlite+aiosqlite:///{self._path}")
        event.listen(engine.sync_engine, "connect", _pragmas)
        async with engine.begin() as connection:
            await connection.run_sync(_metadata.create_all)
        self._engine = engine

    async def close(self) -> None:
        if self._engine is not None:
            await self._engine.dispose()
            self._engine = None

    async def reserve(self, period: str, wanted: int, limit: int) -> int:
        if self._engine is None:
            raise RuntimeError("SqliteQuotaStore.start() has not been called")
        if wanted <= 0:
            return 0
        limit = max(limit, 0)
        try:
            async with self._engine.connect() as connection:
                # BEGIN IMMEDIATE takes the write lock before the read, so the
                # read-then-upsert below is atomic across tasks and processes;
                # contention waits in SQLite's busy_timeout instead of failing.
                await connection.exec_driver_sql("BEGIN IMMEDIATE")
                used = await connection.scalar(
                    select(_quota.c.used).where(_quota.c.period == period)
                )
                granted = min(wanted, max(limit - (used or 0), 0))
                if granted:
                    upsert = insert(_quota).values(period=period, used=granted)
                    await connection.execute(
                        upsert.on_conflict_do_update(
                            index_elements=[_quota.c.period],
                            set_={"used": _quota.c.used + granted},
                        )
                    )
                await connection.commit()
                return granted
        except (SQLAlchemyError, OSError) as error:
            logger.warning("quota reserve failed: %s", type(error).__name__)
            raise to_upstream(error, UpstreamError) from None
