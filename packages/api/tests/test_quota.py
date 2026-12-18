"""QuotaStore: capped atomic reservations. The in-memory fake, SQLite and Postgres share one suite."""

import asyncio
import os
import sqlite3
import threading
import time
from contextlib import asynccontextmanager

import pytest
from coolhunter_api.infrastructure import quota
from coolhunter_api.infrastructure.quota import SqliteQuotaStore
from coolhunter_api.platform.errors import UpstreamError
from coolhunter_api.testing import InMemoryQuotaStore

TEST_DATABASE_URL = os.environ.get("COOLHUNTER_TEST_DATABASE_URL")
NO_DATABASE = "set COOLHUNTER_TEST_DATABASE_URL to a throwaway Postgres to run these"


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(
    params=[
        "memory",
        "sqlite",
        pytest.param(
            "postgres",
            marks=pytest.mark.skipif(TEST_DATABASE_URL is None, reason=NO_DATABASE),
        ),
    ]
)
def opened(request, tmp_path):
    """An async context manager that yields a fresh, empty store of the kind under test."""

    @asynccontextmanager
    async def open_store():
        if request.param == "memory":
            yield InMemoryQuotaStore()
        elif request.param == "sqlite":
            store = SqliteQuotaStore(tmp_path / "q.db")
            await store.start()
            try:
                yield store
            finally:
                await store.close()
        else:
            from coolhunter_api.infrastructure.pg_matcher_stores import SqlQuotaStore
            from coolhunter_api.infrastructure.pg_stores import create_engine
            from sqlalchemy import text

            request.getfixturevalue("migrated_test_database")
            engine = create_engine(TEST_DATABASE_URL)
            try:
                async with engine.begin() as connection:
                    await connection.execute(text("TRUNCATE matcher_quota"))
                yield SqlQuotaStore(engine)
            finally:
                await engine.dispose()

    return open_store


async def _with_store(opened, body):
    async with opened() as store:
        return await body(store)


def test_first_reserve_grants_wanted(opened):
    async def body(store):
        return await store.reserve("2026-12", 5, 10)

    assert run(_with_store(opened, body)) == 5


def test_partial_grant_at_the_limit(opened):
    async def body(store):
        first = await store.reserve("2026-12", 8, 10)
        return first, await store.reserve("2026-12", 5, 10)

    assert run(_with_store(opened, body)) == (8, 2)


def test_first_reserve_is_capped_at_the_limit(opened):
    async def body(store):
        return await store.reserve("2026-12", 50, 10)

    assert run(_with_store(opened, body)) == 10


def test_zero_when_exhausted(opened):
    async def body(store):
        await store.reserve("2026-12", 10, 10)
        return await store.reserve("2026-12", 3, 10)

    assert run(_with_store(opened, body)) == 0


def test_new_period_starts_at_zero(opened):
    async def body(store):
        await store.reserve("2026-11", 10, 10)
        return await store.reserve("2026-12", 4, 10)

    assert run(_with_store(opened, body)) == 4


def test_wanted_zero_grants_zero_and_negative_limit_is_zero(opened):
    async def body(store):
        return await store.reserve("p", 0, 10), await store.reserve("p", 3, -5)

    assert run(_with_store(opened, body)) == (0, 0)


def test_50_concurrent_reserves_never_exceed_the_limit(opened):
    async def body(store):
        return await asyncio.gather(*(store.reserve("p", 1, 30) for _ in range(50)))

    grants = run(_with_store(opened, body))
    assert sum(grants) == 30
    assert sorted(grants) == [0] * 20 + [1] * 30


def test_the_sqlite_file_counts_what_was_granted(tmp_path):
    async def body(store):
        await asyncio.gather(*(store.reserve("p", 1, 30) for _ in range(50)))

    run(_with_sqlite(tmp_path / "q.db", body))
    count = (
        sqlite3.connect(tmp_path / "q.db").execute("SELECT used FROM quota").fetchall()
    )
    assert count == [(30,)]


async def _with_sqlite(path, body):
    store = SqliteQuotaStore(path)
    await store.start()
    try:
        return await body(store)
    finally:
        await store.close()


def test_survives_restart(tmp_path):
    path = tmp_path / "nested" / "q.db"

    async def first(store):
        return await store.reserve("p", 6, 10)

    async def second(store):
        return await store.reserve("p", 6, 10)

    assert run(_with_sqlite(path, first)) == 6
    assert run(_with_sqlite(path, second)) == 4


def test_file_holds_only_period_counts(tmp_path):
    path = tmp_path / "q.db"

    async def body(store):
        await store.reserve("p", 1, 10)

    run(_with_sqlite(path, body))
    db = sqlite3.connect(path)
    tables = [
        r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    ]
    assert tables == ["quota"]
    assert [r[1] for r in db.execute("PRAGMA table_info(quota)")] == ["period", "used"]


def test_reserve_before_start_raises(tmp_path):
    with pytest.raises(RuntimeError):
        run(SqliteQuotaStore(tmp_path / "q.db").reserve("p", 1, 1))


def test_database_failure_is_an_upstream_error_without_the_path(tmp_path):
    path = tmp_path / "secret-dir" / "q.db"

    store = SqliteQuotaStore(path)

    async def go():
        await store.start()
        await store.reserve("p", 1, 5)
        await store._engine.dispose()
        path.unlink()
        path.parent.mkdir(exist_ok=True)
        path.mkdir()  # a directory where the database file should be
        with pytest.raises(UpstreamError) as caught:
            await store.reserve("p", 1, 5)
        assert "secret-dir" not in str(caught.value)
        assert caught.value.__cause__ is None

    run(go())


class _Recording:
    """Forwards to a DBAPI connection and notes every statement run on its cursors."""

    def __init__(self, connection, statements):
        self._connection = connection
        self._statements = statements

    def __getattr__(self, name):
        return getattr(self._connection, name)

    def cursor(self):
        return _RecordingCursor(self._connection.cursor(), self._statements)


class _RecordingCursor:
    def __init__(self, cursor, statements):
        self._cursor = cursor
        self._statements = statements

    def execute(self, sql, *args):
        self._statements.append(sql)
        return self._cursor.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._cursor, name)


def test_first_connections_wait_for_a_locked_database(tmp_path, monkeypatch):
    """Another worker holds the fresh file; the first connection must wait, not fail."""
    path = tmp_path / "q.db"
    statements: list[str] = []
    real_listen = quota.event.listen

    def listen_and_trace(target, name, fn, *args, **kwargs):
        if name != "connect":
            return real_listen(target, name, fn, *args, **kwargs)

        def traced(dbapi_connection, record):
            fn(_Recording(dbapi_connection, statements), record)

        return real_listen(target, name, traced, *args, **kwargs)

    monkeypatch.setattr(quota.event, "listen", listen_and_trace)

    locked = threading.Event()

    def hold_lock():
        holder = sqlite3.connect(path, isolation_level=None)
        holder.execute("BEGIN EXCLUSIVE")
        locked.set()
        time.sleep(0.3)
        holder.close()

    release = threading.Thread(target=hold_lock)
    release.start()
    assert locked.wait(5)

    async def body(store):
        return await store.reserve("2026-12", 1, 10)

    try:
        assert run(_with_sqlite(path, body)) == 1
    finally:
        release.join()

    ours = ("PRAGMA busy_timeout", "PRAGMA journal_mode")
    pragmas = [s for s in statements if s.startswith(ours)]
    assert pragmas == ["PRAGMA busy_timeout=5000", "PRAGMA journal_mode=WAL"]
