"""QuotaStore: capped atomic reservations. The in-memory fake and Postgres share one suite."""

import asyncio
import os
from contextlib import asynccontextmanager

import pytest
from coolhunter_api.testing import InMemoryQuotaStore

TEST_DATABASE_URL = os.environ.get("COOLHUNTER_TEST_DATABASE_URL")
NO_DATABASE = "set COOLHUNTER_TEST_DATABASE_URL to a throwaway Postgres to run these"


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(
    params=[
        "memory",
        pytest.param(
            "postgres",
            marks=pytest.mark.skipif(TEST_DATABASE_URL is None, reason=NO_DATABASE),
        ),
    ]
)
def opened(request):
    """An async context manager that yields a fresh, empty store of the kind under test."""

    @asynccontextmanager
    async def open_store():
        if request.param == "memory":
            yield InMemoryQuotaStore()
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
