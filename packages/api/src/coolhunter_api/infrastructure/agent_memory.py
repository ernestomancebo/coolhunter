"""The model-led shopper's memory on Postgres: a checkpointer and a store.

The checkpointer holds one conversation's working state, so it survives a
restart or a cold start. The store holds what lasts beyond a conversation (the
profile, hunts, summaries), as JSON under a namespace tuple and a key. Both sit
on one psycopg pool, and every row carries the user_key (the HMAC of the Clerk
user id), never the raw id: it is the checkpointer's thread_id and the last part
of every store namespace, so `forget` finds a person's rows by it.

The tables come from the Alembic migration (ADR 0012), never from `setup()`.

Neon's pooled endpoint is PgBouncer in transaction mode (ADR 0015): connections
are autocommit and never prepare statements. The library's own helper would
pass `prepare_threshold=0`, which prepares at the first use, so the pool is
built here instead. A connection is replaced after four minutes, before Neon
suspends an idle compute and closes it.
"""

from dataclasses import dataclass

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.store.postgres.aio import AsyncPostgresStore
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from coolhunter_api.infrastructure.pg_stores import psycopg_url

_MIN_CONNECTIONS = 1
_MAX_CONNECTIONS = 5
_MAX_LIFETIME_SECONDS = 240
_OPEN_TIMEOUT_SECONDS = 10
# store rows are read this many at a time while a person's namespaces are emptied
_PAGE = 100


@dataclass(frozen=True)
class AgentMemory:
    """The checkpointer and the store, and the pool both share."""

    pool: AsyncConnectionPool
    checkpointer: AsyncPostgresSaver
    store: AsyncPostgresStore

    async def forget(self, user_key: str) -> None:
        """Delete every checkpoint and store row of one person."""
        await self.checkpointer.adelete_thread(user_key)
        # every namespace of theirs ends with their key: ("profile", key), ("hunts", key)
        while namespaces := await self.store.alist_namespaces(
            suffix=(user_key,), limit=_PAGE
        ):
            for namespace in namespaces:
                while items := await self.store.asearch(namespace, limit=_PAGE):
                    for item in items:
                        await self.store.adelete(namespace, item.key)

    async def thread_ids(self) -> tuple[str, ...]:
        """Every person's thread that holds a checkpoint: the purge's list of whose
        pending searches to check."""
        async with self.pool.connection() as connection:
            cursor = await connection.execute(
                "SELECT DISTINCT thread_id FROM checkpoints ORDER BY thread_id"
            )
            rows = await cursor.fetchall()
        return tuple(row["thread_id"] for row in rows)

    async def open(self) -> None:
        """Open the pool; the app's lifespan does this before the first request."""
        await self.pool.open(wait=True, timeout=_OPEN_TIMEOUT_SECONDS)

    async def close(self) -> None:
        await self.pool.close()


def build_agent_memory(url: str) -> AgentMemory:
    """The memory on a postgres:// URL, not yet opened. The URL is never echoed back."""
    conninfo = psycopg_url(url).set(drivername="postgresql")
    pool = AsyncConnectionPool(
        conninfo.render_as_string(hide_password=False),
        min_size=_MIN_CONNECTIONS,
        max_size=_MAX_CONNECTIONS,
        max_lifetime=_MAX_LIFETIME_SECONDS,
        kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row},
        open=False,
    )
    return AgentMemory(
        pool=pool,
        checkpointer=AsyncPostgresSaver(pool),  # type: ignore[arg-type]
        store=AsyncPostgresStore(pool),  # type: ignore[arg-type]
    )


async def open_agent_memory(url: str) -> AgentMemory:
    """The memory on a postgres:// URL, opened."""
    memory = build_agent_memory(url)
    await memory.open()
    return memory
