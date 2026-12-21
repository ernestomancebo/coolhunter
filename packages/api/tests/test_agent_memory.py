"""The model-led shopper's memory on Postgres: the checkpointer and the store.

The runs need COOLHUNTER_TEST_DATABASE_URL: a throwaway database the suite
migrates and empties. Without it they skip. The tables come from the Alembic
migration (ADR 0012); nothing here may create them.
"""

import asyncio
import operator
import os
from contextlib import asynccontextmanager
from typing import Annotated, TypedDict

import pytest
from coolhunter_api.testing import USER

TEST_DATABASE_URL = os.environ.get("COOLHUNTER_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    TEST_DATABASE_URL is None,
    reason="start Docker, or set COOLHUNTER_TEST_DATABASE_URL to a throwaway Postgres (COOLHUNTER_TESTCONTAINERS=0 turns the automatic one off)",
)


@pytest.fixture(scope="module")
def migrated():
    from coolhunter_api.entrypoints.migrate import upgrade

    upgrade(TEST_DATABASE_URL)
    return TEST_DATABASE_URL


_TABLES = ("checkpoint_writes", "checkpoint_blobs", "checkpoints", "store")


@asynccontextmanager
async def opened(url):
    """A memory on an emptied database, closed after the scenario."""
    from coolhunter_api.infrastructure.agent_memory import open_agent_memory
    from coolhunter_api.infrastructure.pg_stores import create_engine
    from sqlalchemy import text

    engine = create_engine(url)
    try:
        async with engine.begin() as connection:
            for table in _TABLES:
                await connection.execute(text(f"DELETE FROM {table}"))
    finally:
        await engine.dispose()
    memory = await open_agent_memory(url)
    try:
        yield memory
    finally:
        await memory.close()


@pytest.fixture
def run(migrated):
    def go(scenario):
        async def inside():
            async with opened(migrated) as memory:
                return await scenario(memory)

        return asyncio.run(inside())

    return go


@pytest.fixture
def config():
    return {"configurable": {"thread_id": USER}}


class _State(TypedDict, total=False):
    notes: Annotated[list[str], operator.add]


def _graph(checkpointer):
    from langgraph.graph import END, START, StateGraph

    async def remember(state: _State) -> _State:
        return {"notes": ["seen"]}

    graph = StateGraph(_State)
    graph.add_node("remember", remember)
    graph.add_edge(START, "remember")
    graph.add_edge("remember", END)
    return graph.compile(checkpointer=checkpointer)


def test_the_migration_leaves_the_library_nothing_to_set_up(migrated, run):
    from coolhunter_api.infrastructure.pg_stores import create_engine
    from sqlalchemy import text

    async def versions() -> tuple[int, int]:
        engine = create_engine(migrated)
        try:
            async with engine.connect() as connection:
                saver = await connection.scalar(
                    text("SELECT max(v) FROM checkpoint_migrations")
                )
                store = await connection.scalar(
                    text("SELECT max(v) FROM store_migrations")
                )
                return saver, store
        finally:
            await engine.dispose()

    async def scenario(memory):
        before = await versions()
        await memory.checkpointer.setup()
        await memory.store.setup()
        assert await versions() == before

    run(scenario)


def test_a_conversation_survives_a_restart(migrated, run, config):
    from coolhunter_api.infrastructure.agent_memory import open_agent_memory

    async def scenario(memory):
        await _graph(memory.checkpointer).ainvoke({"notes": ["hello"]}, config)
        # a cold start: a new pool, a new saver, the same database
        restarted = await open_agent_memory(migrated)
        try:
            return await _graph(restarted.checkpointer).aget_state(config)
        finally:
            await restarted.close()

    assert run(scenario).values["notes"] == ["hello", "seen"]


def test_the_store_keeps_a_profile_by_namespace_and_key(run):
    async def scenario(memory):
        await memory.store.aput(("profile", USER), "sizes", {"top": "M"})
        await memory.store.aput(("profile", "other-user"), "sizes", {"top": "XL"})
        item = await memory.store.aget(("profile", USER), "sizes")
        found = await memory.store.asearch(("profile", USER))
        return item, found

    item, found = run(scenario)
    assert item is not None and item.value == {"top": "M"}
    assert [i.key for i in found] == ["sizes"]


def test_forgetting_a_user_deletes_the_store_and_the_checkpoints(run, config):
    async def scenario(memory):
        await _graph(memory.checkpointer).ainvoke({"notes": ["hello"]}, config)
        await memory.store.aput(("profile", USER), "sizes", {"top": "M"})
        await memory.store.aput(("hunts", USER), "1", {"text": "a wedding dress"})
        await memory.store.aput(("profile", "bystander"), "sizes", {"top": "S"})

        await memory.forget(USER)

        return (
            (await _graph(memory.checkpointer).aget_state(config)).values,
            await memory.store.asearch(("profile", USER)),
            await memory.store.asearch(("hunts", USER)),
            await memory.store.aget(("profile", "bystander"), "sizes"),
        )

    state, profile, hunts, bystander = run(scenario)
    assert state == {}
    assert profile == [] and hunts == []
    assert bystander is not None


def test_connections_never_prepare_statements(run):
    # Neon's pooled endpoint is PgBouncer in transaction mode (ADR 0015)
    async def scenario(memory):
        async with memory.pool.connection() as connection:
            return connection.prepare_threshold, connection.autocommit

    assert run(scenario) == (None, True)


def test_the_thread_ids_are_every_person_with_a_checkpoint(run):
    async def scenario(memory):
        for user in (USER, "other-user"):
            await _graph(memory.checkpointer).ainvoke(
                {"notes": ["hello"]}, {"configurable": {"thread_id": user}}
            )
        return await memory.thread_ids()

    assert run(scenario) == tuple(sorted((USER, "other-user")))


def test_a_stale_pending_search_leaves_no_checkpoint_behind(run):
    """The shopper's expiry rewrites the thread and prunes the older checkpoints,
    so no earlier copy of the pending search stays on the database."""
    from datetime import timedelta

    from coolhunter_api.infrastructure.shopper_agent import LangGraphShopperAgent
    from coolhunter_api.testing import (
        NOW,
        FakeClock,
        InMemoryHuntStore,
        InMemoryProfileStore,
    )
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage

    class Plain(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    async def scenario(memory):
        model = Plain(messages=iter([AIMessage("Hi."), AIMessage("Hi again.")]))
        agent = LangGraphShopperAgent(
            chat=lambda: model,
            profiles=InMemoryProfileStore(),
            hunts=InMemoryHuntStore(),
            clock=FakeClock(NOW),
            checkpointer=memory.checkpointer,
            prompt="test",
            threads=memory.thread_ids,
        )
        config = {"configurable": {"thread_id": USER}}
        await agent.turn(USER, "hi", NOW, None, "conv-1")
        # a pending search, as a search tool would have left it
        await agent._graph.aupdate_state(
            config,
            {
                "pending": {
                    "conv-1": {
                        "at": NOW.isoformat(),
                        "search": {"request": {"description": "leather jacket"}},
                    }
                }
            },
            as_node="finish",
        )
        dropped = await agent.expire_pending(NOW + timedelta(seconds=1))
        history = [c async for c in memory.checkpointer.alist(config)]
        state = await agent._graph.aget_state(config)
        return dropped, history, state.values

    dropped, history, values = run(scenario)
    assert dropped == 1
    assert values["pending"] == {}
    assert values["turns"][0]["text"] == "hi"
    assert len(history) == 1
    assert "leather jacket" not in str([c.checkpoint for c in history])


def test_a_turn_first_then_the_sweep_leaves_no_stale_search_on_the_database(run):
    """The next turn drops a stale search from the latest checkpoint; the sweep then
    prunes every thread, so no older checkpoint keeps it either."""
    from datetime import timedelta

    from coolhunter_api.infrastructure.shopper_agent import LangGraphShopperAgent
    from coolhunter_api.testing import (
        NOW,
        FakeClock,
        InMemoryHuntStore,
        InMemoryProfileStore,
    )
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage

    class Plain(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    async def scenario(memory):
        model = Plain(messages=iter([AIMessage("Hi."), AIMessage("Hi again.")]))
        agent = LangGraphShopperAgent(
            chat=lambda: model,
            profiles=InMemoryProfileStore(),
            hunts=InMemoryHuntStore(),
            clock=FakeClock(NOW),
            checkpointer=memory.checkpointer,
            prompt="test",
            threads=memory.thread_ids,
        )
        config = {"configurable": {"thread_id": USER}}
        await agent.turn(USER, "hi", NOW, None, "conv-1")
        await agent._graph.aupdate_state(
            config,
            {
                "pending": {
                    "conv-1": {
                        "at": NOW.isoformat(),
                        "search": {"request": {"description": "leather jacket"}},
                    }
                }
            },
            as_node="finish",
        )
        await agent.turn(USER, "hello", NOW + timedelta(days=31), None, "conv-1")
        before = [c async for c in memory.checkpointer.alist(config)]
        await agent.expire_pending(NOW + timedelta(days=1))
        after = [c async for c in memory.checkpointer.alist(config)]
        values = (await agent._graph.aget_state(config)).values
        return before, after, values

    before, after, values = run(scenario)
    assert len(before) > 1
    assert len(after) == 1
    assert values["pending"] == {}
    assert [t["text"] for t in values["turns"]][-2:] == ["hello", "Hi again."]
