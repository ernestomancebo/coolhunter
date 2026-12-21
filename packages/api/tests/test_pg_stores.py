"""The shopper stores' contract, run against the in-memory fakes and against Postgres.

The Postgres runs need COOLHUNTER_TEST_DATABASE_URL: a throwaway database the
suite migrates and empties. Without it they skip.
"""

import asyncio
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest

START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
LATER = START + timedelta(hours=1)
TEST_DATABASE_URL = os.environ.get("COOLHUNTER_TEST_DATABASE_URL")
NO_DATABASE = "start Docker, or set COOLHUNTER_TEST_DATABASE_URL to a throwaway Postgres (COOLHUNTER_TESTCONTAINERS=0 turns the automatic one off)"


# --- the stores under test


@asynccontextmanager
async def _memory_stores():
    from coolhunter_api.testing import (
        InMemoryColourStudyStore,
        InMemoryConversationHistory,
        InMemoryProfileStore,
    )

    yield (
        InMemoryProfileStore(),
        InMemoryConversationHistory(),
        InMemoryColourStudyStore(),
    )


@pytest.fixture(scope="session")
def migrated_database():
    """Run the migrations once per session against the test database."""
    from coolhunter_api.entrypoints.migrate import upgrade

    upgrade(TEST_DATABASE_URL)
    return TEST_DATABASE_URL


@asynccontextmanager
async def _postgres_stores(url):
    from coolhunter_api.infrastructure.pg_stores import (
        SqlColourStudyStore,
        SqlConversationHistory,
        SqlProfileStore,
        create_engine,
    )
    from sqlalchemy import text

    engine = create_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "TRUNCATE profiles, conversations, conversation_messages, colour_studies"
                )
            )
        yield (
            SqlProfileStore(engine),
            SqlConversationHistory(engine),
            SqlColourStudyStore(engine),
        )
    finally:
        await engine.dispose()


@pytest.fixture(
    params=[
        "memory",
        pytest.param(
            "postgres",
            marks=pytest.mark.skipif(TEST_DATABASE_URL is None, reason=NO_DATABASE),
        ),
    ]
)
def stores(request):
    """A factory: `async with stores() as (profiles, conversations, studies)`."""
    if request.param == "memory":
        return _memory_stores
    url = request.getfixturevalue("migrated_database")
    return lambda: _postgres_stores(url)


def run(stores, scenario):
    async def go():
        async with stores() as opened:
            return await scenario(*opened)

    return asyncio.run(go())


def _message(id, text="hi", role="user", at=START, parts=()):
    from coolhunter_api.application.ports import ConversationMessage

    return ConversationMessage(id=id, role=role, text=text, parts=parts, created_at=at)


# --- the contract


def test_the_stores_implement_their_ports(stores):
    from coolhunter_api.application import ports

    async def scenario(profiles, conversations, studies):
        return (
            isinstance(profiles, ports.ProfileStore),
            isinstance(conversations, ports.ConversationHistory),
            isinstance(studies, ports.ColourStudyStore),
        )

    assert run(stores, scenario) == (True, True, True)


def test_profile_store_returns_an_empty_profile_until_saved_and_after_forget(stores):
    from decimal import Decimal

    from coolhunter_api.domain.profile import (
        BudgetPreference,
        ColourFact,
        MatchPreference,
        Measurements,
        Profile,
        Season,
        SizeFact,
    )

    profile = (
        Profile()
        .set(MatchPreference(value="exact", confirmed_at=START), START)
        .set(SizeFact(garment_class="outer", value="M", confirmed_at=START), START)
        .set(
            SizeFact(garment_class="footwear", value="EU 42", confirmed_at=START), LATER
        )
        .set(Measurements(height_cm=Decimal("172.5"), confirmed_at=START), START)
        .set(
            BudgetPreference(
                kind="max_price",
                max_price=Decimal("79.99"),
                currency="EUR",
                confirmed_at=START,
            ),
            START,
        )
        .set(ColourFact(season=Season.SOFT_AUTUMN, confirmed_at=START), LATER)
    )

    async def scenario(profiles, _conversations, _studies):
        empty = await profiles.load("a")
        await profiles.save("a", profile)
        saved = await profiles.load("a"), await profiles.load("b")
        await profiles.forget("a")
        await profiles.forget("a")
        return empty, saved, await profiles.load("a")

    assert run(stores, scenario) == (Profile(), (profile, Profile()), Profile())


def test_profile_store_replaces_the_profile_on_save(stores):
    from coolhunter_api.domain.profile import MatchPreference, Profile

    first = Profile().set(MatchPreference(value="exact", confirmed_at=START), START)
    second = Profile().set(MatchPreference(value="style", confirmed_at=LATER), LATER)

    async def scenario(profiles, _conversations, _studies):
        await profiles.save("a", first)
        await profiles.save("a", second)
        return await profiles.load("a")

    assert run(stores, scenario) == second


def test_profile_store_keeps_a_budget_waiting_for_its_currency(stores):
    from decimal import Decimal

    from coolhunter_api.domain.profile import MatchPreference, PendingBudget, Profile

    profile = (
        Profile()
        .set(MatchPreference(value="exact", confirmed_at=START), START)
        .await_currency(
            PendingBudget(kind="max_price", max_price=Decimal("80.50"), stated_at=LATER)
        )
    )

    async def scenario(profiles, _conversations, _studies):
        await profiles.save("a", profile)
        return await profiles.load("a")

    assert run(stores, scenario) == profile


def test_conversation_store_keeps_conversations_per_user_newest_activity_first(stores):
    async def scenario(_profiles, conversations, _studies):
        first = await conversations.create_conversation("a", START)
        second = await conversations.create_conversation("a", START, title="Colours")
        other = await conversations.create_conversation("b", START)
        await conversations.append_message("a", first.id, _message("m1", at=LATER))
        return (
            first,
            second,
            other,
            await conversations.list_conversations("a"),
            await conversations.get_conversation("a", other.id),
            await conversations.get_conversation("b", other.id),
        )

    first, second, other, listed, hidden, seen = run(stores, scenario)
    assert len({first.id, second.id, other.id}) == 3
    assert (first.title, first.archived, first.created_at) == (None, False, START)
    assert second.title == "Colours"
    assert [t.id for t in listed] == [first.id, second.id]
    assert listed[0].updated_at == LATER
    assert hidden is None
    assert seen == other


def test_conversation_store_lists_equal_activity_in_creation_order(stores):
    async def scenario(_profiles, conversations, _studies):
        made = [await conversations.create_conversation("a", START) for _ in range(3)]
        return [t.id for t in made], [
            t.id for t in await conversations.list_conversations("a")
        ]

    made, listed = run(stores, scenario)
    assert listed == made


def test_conversation_store_renames_archives_and_deletes(stores):
    from coolhunter_api.platform.errors import ConversationNotFound

    async def scenario(_profiles, conversations, _studies):
        conversation = await conversations.create_conversation("a", START)
        await conversations.rename_conversation("a", conversation.id, "  Winter coat  ")
        await conversations.set_archived("a", conversation.id, True)
        renamed = await conversations.get_conversation("a", conversation.id)
        await conversations.set_archived("a", conversation.id, False)
        unarchived = await conversations.get_conversation("a", conversation.id)
        await conversations.append_message("a", conversation.id, _message("m1"))
        await conversations.delete_conversation("a", conversation.id)
        await conversations.delete_conversation("a", conversation.id)
        gone = await conversations.get_conversation("a", conversation.id)
        failures = []
        for call in (
            lambda: conversations.rename_conversation("a", conversation.id, "x"),
            lambda: conversations.set_archived("a", conversation.id, True),
            lambda: conversations.load_messages("a", conversation.id),
            lambda: conversations.append_message("a", conversation.id, _message("m2")),
        ):
            try:
                await call()
            except ConversationNotFound:
                failures.append(True)
        return renamed, unarchived, gone, failures

    renamed, unarchived, gone, failures = run(stores, scenario)
    assert (renamed.title, renamed.archived, renamed.updated_at) == (
        "Winter coat",
        True,
        START,
    )
    assert unarchived.archived is False
    assert gone is None
    assert failures == [True] * 4


def test_conversation_store_rejects_a_blank_title(stores):
    from pydantic import ValidationError

    async def scenario(_profiles, conversations, _studies):
        conversation = await conversations.create_conversation("a", START)
        try:
            await conversations.rename_conversation("a", conversation.id, "   ")
        except ValidationError:
            return (await conversations.get_conversation("a", conversation.id)).title
        return "accepted"

    assert run(stores, scenario) is None


def test_conversation_store_hides_conversations_of_other_users(stores):
    from coolhunter_api.platform.errors import ConversationNotFound

    async def scenario(_profiles, conversations, _studies):
        conversation = await conversations.create_conversation("a", START)
        await conversations.append_message("a", conversation.id, _message("m1"))
        failures = 0
        for call in (
            lambda: conversations.load_messages("b", conversation.id),
            lambda: conversations.rename_conversation("b", conversation.id, "mine now"),
            lambda: conversations.set_archived("b", conversation.id, True),
            lambda: conversations.append_message("b", conversation.id, _message("m2")),
        ):
            try:
                await call()
            except ConversationNotFound:
                failures += 1
        await conversations.delete_conversation("b", conversation.id)
        await conversations.forget("b")
        return (
            conversation,
            failures,
            await conversations.get_conversation("a", conversation.id),
            await conversations.load_messages("a", conversation.id),
            await conversations.list_conversations("b"),
        )

    conversation, failures, kept, messages, theirs = run(stores, scenario)
    assert failures == 4
    assert kept.id == conversation.id and kept.title is None
    assert [m.id for m in messages] == ["m1"]
    assert theirs == ()


def test_conversation_store_opens_a_conversation_under_the_id_the_chat_app_chose(
    stores,
):
    async def scenario(_profiles, conversations, _studies):
        made = await conversations.create_conversation(
            "a", START, conversation_id="chat-abc123"
        )
        again = await conversations.create_conversation(
            "a", LATER, title="ignored", conversation_id="chat-abc123"
        )
        return made, again, await conversations.list_conversations("a")

    made, again, listed = run(stores, scenario)
    assert made.id == "chat-abc123"
    assert made.created_at == START and made.title is None
    # opening it again is a no-op that returns the conversation as it stands
    assert again == made
    assert [t.id for t in listed] == ["chat-abc123"]


def test_conversation_store_refuses_an_id_another_user_holds(stores):
    from coolhunter_api.platform.errors import ConversationNotFound

    async def scenario(_profiles, conversations, _studies):
        await conversations.create_conversation(
            "a", START, conversation_id="chat-abc123"
        )
        try:
            await conversations.create_conversation(
                "b", LATER, conversation_id="chat-abc123"
            )
        except ConversationNotFound:
            refused = True
        else:
            refused = False
        return (
            refused,
            await conversations.list_conversations("b"),
            await conversations.get_conversation("a", "chat-abc123"),
        )

    refused, theirs, kept = run(stores, scenario)
    assert refused
    assert theirs == ()
    assert kept is not None and kept.created_at == START


def test_conversation_store_appends_messages_in_order_and_replaces_by_id(stores):
    swatch = {"type": "data-palette", "data": {"season": "Soft Autumn", "n": 1.5}}

    async def scenario(_profiles, conversations, _studies):
        conversation = await conversations.create_conversation("a", START)
        await conversations.append_message("a", conversation.id, _message("m1", "hi"))
        await conversations.append_message(
            "a",
            conversation.id,
            _message("m2", "Soft Autumn", "assistant", parts=(swatch,)),
        )
        await conversations.append_message(
            "a", conversation.id, _message("m1", "hello")
        )
        return await conversations.load_messages("a", conversation.id)

    messages = run(stores, scenario)
    assert [(m.id, m.role, m.text) for m in messages] == [
        ("m1", "user", "hello"),
        ("m2", "assistant", "Soft Autumn"),
    ]
    assert messages[1].parts == (swatch,)
    assert messages[0].created_at == START


def test_conversation_store_keeps_message_ids_per_conversation(stores):
    async def scenario(_profiles, conversations, _studies):
        one = await conversations.create_conversation("a", START)
        two = await conversations.create_conversation("a", START)
        await conversations.append_message("a", one.id, _message("m1", "first"))
        await conversations.append_message("a", two.id, _message("m1", "second"))
        return (
            await conversations.load_messages("a", one.id),
            await conversations.load_messages("a", two.id),
        )

    one, two = run(stores, scenario)
    assert [m.text for m in one] == ["first"]
    assert [m.text for m in two] == ["second"]


def test_conversation_store_never_moves_updated_at_backwards(stores):
    async def scenario(_profiles, conversations, _studies):
        conversation = await conversations.create_conversation("a", START)
        await conversations.append_message(
            "a", conversation.id, _message("m1", at=LATER)
        )
        await conversations.append_message(
            "a", conversation.id, _message("m2", at=START)
        )
        return await conversations.get_conversation("a", conversation.id)

    assert run(stores, scenario).updated_at == LATER


def test_conversation_store_lists_expired_conversations_and_deletes_none(stores):
    from coolhunter_api.application.ports import ConversationRef

    cutoff = START + timedelta(days=30)

    async def scenario(_profiles, conversations, _studies):
        old = await conversations.create_conversation("a", START)
        await conversations.append_message("a", old.id, _message("m1"))
        older = await conversations.create_conversation("c", START - timedelta(days=1))
        busy = await conversations.create_conversation("b", START)
        await conversations.append_message("b", busy.id, _message("m1", at=cutoff))
        expired = await conversations.expired(cutoff)
        return (
            old,
            older,
            expired,
            await conversations.get_conversation("a", old.id),
            await conversations.load_messages("a", old.id),
        )

    old, older, expired, kept, messages = run(stores, scenario)
    assert expired == (
        ConversationRef(user_key="a", conversation_id=old.id),
        ConversationRef(user_key="c", conversation_id=older.id),
    )
    assert kept == old.model_copy(update={"updated_at": START})
    assert [m.id for m in messages] == ["m1"]


def test_conversation_store_forget_drops_only_that_user(stores):
    async def scenario(_profiles, conversations, _studies):
        mine = await conversations.create_conversation("a", START)
        await conversations.append_message("a", mine.id, _message("m1"))
        kept = await conversations.create_conversation("b", START)
        await conversations.forget("a")
        return (
            kept,
            await conversations.list_conversations("a"),
            await conversations.list_conversations("b"),
            await conversations.get_conversation("a", mine.id),
        )

    kept, mine, theirs, gone = run(stores, scenario)
    assert mine == ()
    assert theirs == (kept,)
    assert gone is None


def test_colour_study_store_saves_loads_replaces_and_clears(stores):
    from coolhunter_api.application.ports import ColourStudy
    from coolhunter_api.domain.colour import StudyAnswers

    study = ColourStudy(step="awaiting_selfie", updated_at=START)
    answered = study.model_copy(
        update={"answers": StudyAnswers(jewellery="gold"), "updated_at": LATER}
    )

    async def scenario(_profiles, _conversations, studies):
        before = await studies.load("a")
        await studies.save("a", study)
        loaded = await studies.load("a"), await studies.load("b")
        await studies.save("a", answered)
        replaced = await studies.load("a")
        await studies.clear("a")
        await studies.clear("a")
        return before, loaded, replaced, await studies.load("a")

    assert run(stores, scenario) == (None, (study, None), answered, None)


def test_colour_study_store_purges_studies_idle_since_the_cutoff(stores):
    from coolhunter_api.application.ports import ColourStudy

    cutoff = START + timedelta(days=30)

    async def scenario(_profiles, _conversations, studies):
        await studies.save("a", ColourStudy(step="awaiting_selfie", updated_at=START))
        await studies.save(
            "b", ColourStudy(step="awaiting_selfie", updated_at=START - timedelta(1))
        )
        await studies.save("c", ColourStudy(step="awaiting_selfie", updated_at=cutoff))
        purged = await studies.purge(cutoff)
        again = await studies.purge(cutoff)
        return (
            purged,
            again,
            await studies.load("a"),
            await studies.load("b"),
            await studies.load("c"),
        )

    purged, again, a, b, c = run(stores, scenario)
    assert (purged, again, a, b) == (2, 0, None, None)
    assert c is not None and c.updated_at == cutoff


def test_colour_study_store_round_trips_a_readout(stores):
    from coolhunter_api.application.ports import ColourStudy
    from coolhunter_api.domain.colour import ColourReadout, Lab, StudyAnswers
    from coolhunter_api.domain.profile import Season

    readout = ColourReadout(
        undertone="warm",
        lightness="medium",
        chroma="soft",
        contrast="low",
        balanced_by="gray_world",
        skin=Lab(L=61.234567891, a=8.4567891234, b=17.1),
        hair=Lab(L=30, a=5, b=10),
        iris=Lab(L=40.5, a=-3.25, b=8),
    )
    study = ColourStudy(
        step="playback",
        readout=readout,
        answers=StudyAnswers(jewellery="gold", tan="tans"),
        season=Season.SOFT_AUTUMN,
        updated_at=LATER,
    )

    async def scenario(_profiles, _conversations, studies):
        await studies.save("a", study)
        return await studies.load("a")

    assert run(stores, scenario) == study


# --- the URL and engine


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (
            "postgres://u:p@ep-x-pooler.neon.tech/neondb?sslmode=require",
            "postgresql+psycopg://u:p@ep-x-pooler.neon.tech/neondb?sslmode=require",
        ),
        (
            "postgresql://u:p@ep-x.neon.tech/neondb?sslmode=require&channel_binding=require",
            (
                "postgresql+psycopg://u:p@ep-x.neon.tech/neondb"
                "?sslmode=require&channel_binding=require"
            ),
        ),
        (
            "postgresql+psycopg://u:p@localhost:5433/db",
            "postgresql+psycopg://u:p@localhost:5433/db",
        ),
    ],
)
def test_neon_urls_get_the_psycopg_driver_and_keep_their_query(given, expected):
    from coolhunter_api.infrastructure.pg_stores import psycopg_url
    from sqlalchemy.engine import make_url

    url = psycopg_url(given)
    want = make_url(expected)
    assert url.drivername == "postgresql+psycopg"
    assert (url.username, url.password, url.host, url.port, url.database) == (
        want.username,
        want.password,
        want.host,
        want.port,
        want.database,
    )
    assert dict(url.query) == dict(want.query)


@pytest.mark.parametrize(
    "given", ["mysql://u:p@h/db", "postgresql+asyncpg://u:p@h/db", "sqlite:///x.db"]
)
def test_other_urls_are_rejected_without_echoing_them(given):
    from coolhunter_api.infrastructure.pg_stores import psycopg_url

    with pytest.raises(ValueError) as caught:
        psycopg_url(given)
    assert "u:p" not in str(caught.value) and "x.db" not in str(caught.value)


def test_the_engine_turns_off_prepared_statements_for_the_pooler(monkeypatch):
    from coolhunter_api.infrastructure import pg_stores

    made = {}
    real = pg_stores.create_async_engine

    def spy(url, **kwargs):
        made.update(kwargs)
        return real(url, **kwargs)

    monkeypatch.setattr(pg_stores, "create_async_engine", spy)
    engine = pg_stores.create_engine("postgres://u:p@h/db?sslmode=require")
    try:
        assert engine.dialect.driver == "psycopg"
        _args, params = engine.dialect.create_connect_args(engine.url)
        assert params["sslmode"] == "require"
        assert made["connect_args"] == {"prepare_threshold": None}
    finally:
        asyncio.run(engine.dispose())


def test_the_engine_pools_connections_and_recycles_them_before_neon_suspends(
    monkeypatch,
):
    from coolhunter_api.infrastructure import pg_stores

    made = {}
    real = pg_stores.create_async_engine

    def spy(url, **kwargs):
        made.update(kwargs)
        return real(url, **kwargs)

    monkeypatch.setattr(pg_stores, "create_async_engine", spy)
    engine = pg_stores.create_engine("postgres://u:p@h/db?sslmode=require")
    try:
        # a ping on every checkout costs a round trip per database call; a
        # connection older than Neon's 5-minute idle suspend is replaced instead
        assert not made.get("pool_pre_ping", False)
        assert made["pool_recycle"] < 300
        assert made["pool_size"] >= 1
        assert engine.pool.size() == made["pool_size"]
    finally:
        asyncio.run(engine.dispose())


def test_a_failing_database_raises_upstream_error_without_the_url():
    from coolhunter_api.infrastructure.pg_stores import SqlProfileStore, create_engine
    from coolhunter_api.platform.errors import UpstreamError

    async def scenario():
        engine = create_engine(
            "postgresql://secret_user:secret_pw@127.0.0.1:1/db?connect_timeout=1"
        )
        try:
            await SqlProfileStore(engine).load("a")
        finally:
            await engine.dispose()

    with pytest.raises(UpstreamError) as caught:
        asyncio.run(scenario())
    assert "secret" not in str(caught.value)
    assert caught.value.__cause__ is None


@pytest.mark.skipif(TEST_DATABASE_URL is None, reason=NO_DATABASE)
def test_deleting_a_conversation_and_forgetting_a_user_leave_no_products_part_rows(
    migrated_database,
):
    from coolhunter_api.application.forget_me import ForgetMe
    from coolhunter_api.application.purge import DeleteConversation
    from coolhunter_api.testing import (
        FakeSelfieInbox,
        InMemoryConversationBlobs,
    )
    from sqlalchemy import text

    part = {
        "type": "data-products",
        "data": {
            "query": "linen shirt",
            "filters": {"country": "US"},
            "cursor": None,
            "items": [{"product_id": "gid://shopify/p/test-1", "variant_id": "v1"}],
        },
    }

    async def count(engine):
        async with engine.connect() as connection:
            result = await connection.execute(
                text("SELECT count(*) FROM conversation_messages")
            )
            return result.scalar_one()

    async def go():
        from coolhunter_api.infrastructure.pg_stores import (
            SqlColourStudyStore,
            SqlConversationHistory,
            SqlProfileStore,
            create_engine,
        )

        engine = create_engine(migrated_database)
        try:
            async with engine.begin() as connection:
                await connection.execute(
                    text(
                        "TRUNCATE profiles, conversations, conversation_messages,"
                        " colour_studies"
                    )
                )
            conversations = SqlConversationHistory(engine)
            blobs = InMemoryConversationBlobs()
            for user in ("a", "b"):
                kept = await conversations.create_conversation(user, START)
                await conversations.append_message(
                    user,
                    kept.id,
                    _message("m1", role="assistant", parts=(part,)),
                )
                if user == "a":
                    first = kept
            stored = await conversations.load_messages("a", first.id)
            await DeleteConversation(conversations, blobs)("a", first.id)
            after_delete = await count(engine)
            await ForgetMe(
                SqlProfileStore(engine),
                conversations,
                SqlColourStudyStore(engine),
                blobs,
                FakeSelfieInbox(),
            )("b", "owner-b")
            return stored, after_delete, await count(engine)
        finally:
            await engine.dispose()

    stored, after_delete, after_forget = asyncio.run(go())

    assert stored[0].parts == (part,)
    assert after_delete == 1
    assert after_forget == 0


def test_mutate_concurrent_disjoint_facts_on_one_store(stores):
    from coolhunter_api.domain.profile import MatchPreference, SizeFact

    async def scenario(profiles, conversations, studies):
        await asyncio.gather(
            *(
                profiles.mutate(
                    "mutating-user",
                    lambda p, cls=cls: p.set(
                        SizeFact(garment_class=cls, value="M", confirmed_at=START),
                        START,
                    ),
                )
                for cls in ("outer", "top", "pants", "footwear")
            ),
            profiles.mutate(
                "mutating-user",
                lambda p: p.set(
                    MatchPreference(value="style", confirmed_at=START), START
                ),
            ),
        )
        return await profiles.load("mutating-user")

    profile = run(stores, scenario)
    assert sorted(s.garment_class for s in profile.sizes) == [
        "footwear",
        "outer",
        "pants",
        "top",
    ]
    assert profile.match is not None


@pytest.mark.skipif(TEST_DATABASE_URL is None, reason=NO_DATABASE)
def test_two_application_instances_sharing_the_database_do_not_lose_writes(
    migrated_database,
):
    """Two engines stand for two containers: each serializes through Postgres."""
    from coolhunter_api.domain.profile import MatchPreference, SizeFact
    from coolhunter_api.infrastructure.agent_memory import open_agent_memory
    from coolhunter_api.infrastructure.pg_stores import SqlProfileStore, create_engine
    from coolhunter_api.infrastructure.store_stores import StoreProfileStore

    async def scenario():
        first, second = (
            create_engine(migrated_database),
            create_engine(migrated_database),
        )
        memory = await open_agent_memory(migrated_database)
        try:
            for kind in ("sql", "langgraph"):
                key = f"two-instances-{kind}"
                if kind == "sql":
                    a, b = SqlProfileStore(first), SqlProfileStore(second)
                else:
                    a = StoreProfileStore(memory.store, first)
                    b = StoreProfileStore(memory.store, second)
                await asyncio.gather(
                    *(
                        store.mutate(
                            key,
                            lambda p, cls=cls: p.set(
                                SizeFact(
                                    garment_class=cls, value="M", confirmed_at=START
                                ),
                                START,
                            ),
                        )
                        for store, cls in (
                            (a, "outer"),
                            (b, "top"),
                            (a, "pants"),
                            (b, "footwear"),
                        )
                    ),
                    b.mutate(
                        key,
                        lambda p: p.set(
                            MatchPreference(value="exact", confirmed_at=START), START
                        ),
                    ),
                )
                held = await a.load(key)
                assert len(held.sizes) == 4 and held.match is not None, kind
                await a.forget(key)
        finally:
            await memory.close()
            await first.dispose()
            await second.dispose()

    asyncio.run(scenario())
