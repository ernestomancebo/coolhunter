"""ConversationStore: the in-memory fake, the SQLite adapter and Postgres share one behaviour suite."""

import asyncio
import os
import sqlite3
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from coolhunter_api.application.conversation_key import conversation_key
from coolhunter_api.application.conversation_rows import rows_from_report
from coolhunter_api.application.ports import MAX_STORED_MESSAGES, ConversationStore
from coolhunter_api.domain.conversation import (
    Budget,
    ChatMessage,
    Correction,
    StoredGarment,
    StoredListing,
)
from coolhunter_api.domain.description import Description
from coolhunter_api.domain.garment import Association, Garment
from coolhunter_api.domain.listing import Listing
from coolhunter_api.domain.match import (
    GarmentResult,
    Match,
    MatchReport,
    PersonResult,
    Versions,
)
from coolhunter_api.domain.photo import Box, Person
from coolhunter_api.infrastructure.conversation_store import SqliteConversationStore
from coolhunter_api.platform.errors import UpstreamError
from coolhunter_api.testing import InMemoryConversationStore
from sqlalchemy.ext.asyncio import AsyncEngine

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def at(days=0, minutes=0):
    return T0 + timedelta(days=days, minutes=minutes)


def listing(listing_id, price="40.50"):
    return StoredListing(
        id=listing_id,
        title=f"Title {listing_id}",
        price=Decimal(price),
        currency="USD",
        merchant="Shop",
        link=f"https://shop.example/{listing_id}",
        rank=int(listing_id.split("-")[1]),
        score=0.5,
    )


def garment(garment_id, ids, status="found"):
    return StoredGarment(
        id=garment_id,
        person_label="Person 1",
        class_name="top",
        description=f"garment {garment_id}",
        status=status,
        listing_ids=tuple(ids),
    )


def message(text, minutes=0, role="person"):
    return ChatMessage(role=role, text=text, at=at(minutes=minutes))


def two_garments():
    return (
        [garment(1, ["1-1", "1-2"]), garment(2, ["2-1"])],
        [listing("1-1"), listing("1-2", "99"), listing("2-1")],
    )


TEST_DATABASE_URL = os.environ.get("COOLHUNTER_TEST_DATABASE_URL")
NO_DATABASE = "set COOLHUNTER_TEST_DATABASE_URL to a throwaway Postgres to run these"
MATCHER_TABLES = (
    "matcher_quota, matcher_conversations, matcher_garments, matcher_listings, "
    "matcher_messages, matcher_corrections, matcher_budgets"
)


@asynccontextmanager
async def postgres_store(url):
    from coolhunter_api.infrastructure.pg_matcher_stores import SqlConversationStore
    from coolhunter_api.infrastructure.pg_stores import create_engine
    from sqlalchemy import text

    engine = create_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(text(f"TRUNCATE {MATCHER_TABLES} CASCADE"))
        yield SqlConversationStore(engine), engine
    finally:
        await engine.dispose()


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
def make_store(request, tmp_path):
    """An async context manager that yields a fresh, empty store of the kind under test."""

    @asynccontextmanager
    async def open_store():
        if request.param == "memory":
            yield InMemoryConversationStore()
        elif request.param == "sqlite":
            store = SqliteConversationStore(tmp_path / "c.db")
            await store.start()
            try:
                yield store
            finally:
                await store.close()
        else:
            request.getfixturevalue("migrated_test_database")
            async with postgres_store(TEST_DATABASE_URL) as (store, _):
                yield store

    return open_store


def run_with(make_store, body):
    async def main():
        async with make_store() as store:
            return await body(store)

    return asyncio.run(main())


def test_satisfies_the_port(make_store):
    async def body(store):
        return isinstance(store, ConversationStore)

    assert run_with(make_store, body)


def test_unknown_key_loads_none(make_store):
    async def body(store):
        return await store.load("nobody")

    assert run_with(make_store, body) is None


def test_round_trip_of_every_method(make_store):
    garments, listings = two_garments()

    async def body(store):
        await store.start_session("k", garments, listings, at(minutes=1))
        await store.append_message("k", message("hi", 2))
        await store.append_message("k", message("hello", 3, "agent"))
        await store.set_budget(
            "k", Budget(garment_id=1, band_index=2, max_price=None), at(minutes=4)
        )
        await store.add_correction(
            "k", Correction(garment_id=2, text="blue shirt", at=at(minutes=5))
        )
        return await store.load("k")

    state = run_with(make_store, body)
    assert state.session == 1
    assert state.garments == tuple(garments)
    assert state.listings == {x.id: x for x in listings}
    assert state.listings["1-2"].price == Decimal(99)
    assert [m.text for m in state.messages] == ["hi", "hello"]
    assert state.messages[1].role == "agent"
    assert state.corrections[0].text == "blue shirt"
    assert state.budget == Budget(garment_id=1, band_index=2, max_price=None)
    assert state.updated_at == at(minutes=5)


def test_budget_without_a_price_and_a_replaced_budget(make_store):
    async def body(store):
        await store.set_budget(
            "k", Budget(garment_id=None, band_index=1, max_price=None), at(1)
        )
        first = (await store.load("k")).budget
        await store.set_budget(
            "k", Budget(garment_id=3, band_index=None, max_price=Decimal(20)), at(2)
        )
        return first, (await store.load("k")).budget

    first, second = run_with(make_store, body)
    assert first == Budget(garment_id=None, band_index=1, max_price=None)
    assert second == Budget(garment_id=3, band_index=None, max_price=Decimal(20))


def test_load_returns_the_last_n_messages_oldest_first(make_store):
    async def body(store):
        for i in range(5):
            await store.append_message("k", message(f"m{i}", i))
        return (await store.load("k", 3)).messages, (await store.load("k")).messages

    last3, everything = run_with(make_store, body)
    assert [m.text for m in last3] == ["m2", "m3", "m4"]
    assert len(everything) == 5


def test_start_session_replaces_the_old_session_but_keeps_messages(make_store):
    garments, listings = two_garments()

    async def body(store):
        await store.start_session("k", garments, listings, at(minutes=1))
        await store.append_message("k", message("first photo chat", 2))
        await store.set_budget(
            "k", Budget(garment_id=1, band_index=1, max_price=None), at(3)
        )
        await store.add_correction(
            "k", Correction(garment_id=1, text="x", at=at(minutes=4))
        )
        await store.start_session(
            "k", [garment(1, ["1-1"])], [listing("1-1", "7")], at(minutes=10)
        )
        return await store.load("k")

    state = run_with(make_store, body)
    assert state.session == 2
    assert [g.id for g in state.garments] == [1]
    assert list(state.listings) == ["1-1"]
    assert state.listings["1-1"].price == Decimal(7)
    assert state.corrections == ()
    assert state.budget is None
    assert [m.text for m in state.messages] == ["first photo chat"]


def test_save_listings_replaces_only_that_garment(make_store):
    garments, listings = two_garments()

    async def body(store):
        await store.start_session("k", garments, listings, at(minutes=1))
        await store.save_listings(
            "k", 2, [listing("2-1", "5"), listing("2-2", "6")], "found", at(minutes=2)
        )
        await store.save_listings("k", 1, [], "not_found", at(minutes=3))
        return await store.load("k")

    state = run_with(make_store, body)
    by_id = {g.id: g for g in state.garments}
    assert by_id[1].status == "not_found"
    assert by_id[1].listing_ids == ()
    assert by_id[2].status == "found"
    assert by_id[2].listing_ids == ("2-1", "2-2")
    assert sorted(state.listings) == ["2-1", "2-2"]
    assert state.listings["2-1"].price == Decimal(5)
    assert state.updated_at == at(minutes=3)


def test_forget_deletes_everything_for_the_key_and_nothing_else(make_store):
    garments, listings = two_garments()

    async def body(store):
        for key in ("a", "b"):
            await store.start_session(key, garments, listings, at(minutes=1))
            await store.append_message(key, message("hi", 2))
            await store.set_budget(
                key, Budget(garment_id=1, band_index=1, max_price=None), at(3)
            )
            await store.add_correction(
                key, Correction(garment_id=1, text="x", at=at(minutes=4))
            )
        await store.forget("a")
        await store.forget("never-there")
        return await store.load("a"), await store.load("b")

    gone, kept = run_with(make_store, body)
    assert gone is None
    assert len(kept.garments) == 2 and len(kept.listings) == 3
    assert len(kept.messages) == 1 and len(kept.corrections) == 1
    assert kept.budget is not None


def test_forget_leaves_no_rows_in_any_table(tmp_path):
    garments, listings = two_garments()

    async def body():
        store = SqliteConversationStore(tmp_path / "c.db")
        await store.start()
        await store.start_session("a", garments, listings, at(minutes=1))
        await store.append_message("a", message("hi", 2))
        await store.set_budget(
            "a", Budget(garment_id=1, band_index=1, max_price=None), at(3)
        )
        await store.add_correction(
            "a", Correction(garment_id=1, text="x", at=at(minutes=4))
        )
        await store.forget("a")
        await store.close()

    asyncio.run(body())
    with sqlite3.connect(tmp_path / "c.db") as db:
        names = [
            r[0]
            for r in db.execute("select name from sqlite_master where type='table'")
        ]
        counts = [db.execute(f"select count(*) from {n}").fetchone()[0] for n in names]
    assert len(names) == 6 and counts == [0] * 6


def test_purge_deletes_only_stale_conversations(make_store):
    garments, listings = two_garments()

    async def body(store):
        await store.start_session("old", garments, listings, at(days=-40))
        await store.append_message("old", message("hi", -40 * 1440))
        await store.start_session("fresh", garments, listings, at(days=-1))
        await store.start_session("edge", garments, listings, at(days=-30))
        removed = await store.purge(at(days=-30))
        again = await store.purge(at(days=-30))
        return (
            removed,
            again,
            await store.load("old"),
            await store.load("fresh"),
            await store.load("edge"),
        )

    removed, again, old, fresh, edge = run_with(make_store, body)
    assert (removed, again) == (1, 0)
    assert old is None
    assert fresh is not None and len(fresh.garments) == 2
    assert edge is not None


def test_a_recent_write_keeps_a_conversation_alive(make_store):
    async def body(store):
        await store.append_message("k", message("old", -50 * 1440))
        await store.append_message("k", message("new", 0))
        return await store.purge(at(days=-30)), await store.load("k")

    removed, state = run_with(make_store, body)
    assert removed == 0
    assert [m.text for m in state.messages] == ["old", "new"]


def test_writes_to_an_unknown_key_create_it_at_session_zero(make_store):
    async def body(store):
        await store.append_message("k", message("hi"))
        return await store.load("k")

    state = run_with(make_store, body)
    assert state.session == 0 and state.garments == ()


def test_concurrent_writes_do_not_fail(tmp_path):
    garments, listings = two_garments()

    async def body():
        store = SqliteConversationStore(tmp_path / "c.db")
        await store.start()
        writes = [store.append_message("k", message(f"a{i}", i)) for i in range(20)] + [
            store.start_session(f"s{i}", garments, listings, at(minutes=i))
            for i in range(5)
        ]
        await asyncio.gather(*writes)
        state = await store.load("k", 100)
        await store.close()
        return state

    state = asyncio.run(body())
    assert len(state.messages) == 20


def test_two_processes_style_writers_on_one_file(tmp_path):
    async def body():
        one, two = (
            SqliteConversationStore(tmp_path / "c.db"),
            SqliteConversationStore(tmp_path / "c.db"),
        )
        await asyncio.gather(one.start(), two.start())
        await asyncio.gather(
            *[one.append_message("k", message(f"a{i}", i)) for i in range(10)],
            *[two.append_message("k", message(f"b{i}", i)) for i in range(10)],
        )
        state = await one.load("k", 100)
        await asyncio.gather(one.close(), two.close())
        return state

    assert len(asyncio.run(body()).messages) == 20


def test_start_switches_to_wal_once_another_writer_lets_go(tmp_path):
    # SQLite refuses the switch to WAL at once, without waiting out busy_timeout,
    # while another connection holds the write lock on the file.
    path = tmp_path / "c.db"
    holder = sqlite3.connect(path, isolation_level=None)
    holder.execute("create table other (x)")
    holder.execute("BEGIN IMMEDIATE")

    async def body():
        store = SqliteConversationStore(path)

        async def let_go():
            await asyncio.sleep(0.2)
            holder.execute("COMMIT")

        await asyncio.gather(store.start(), let_go())
        await store.close()

    asyncio.run(body())
    holder.close()
    with sqlite3.connect(path) as db:
        assert db.execute("pragma journal_mode").fetchone()[0] == "wal"


def test_no_blob_columns_and_no_bytes_stored(tmp_path):
    garments, listings = two_garments()

    async def body():
        store = SqliteConversationStore(tmp_path / "c.db")
        await store.start()
        await store.start_session("k", garments, listings, at(minutes=1))
        await store.close()

    asyncio.run(body())
    with sqlite3.connect(tmp_path / "c.db") as db:
        tables = [
            r[0]
            for r in db.execute("select name from sqlite_master where type='table'")
        ]
        types = {
            (t, c[1]): c[2].upper()
            for t in tables
            for c in db.execute(f"pragma table_info({t})")
        }
        stored = {
            db.execute(f"select typeof({c}) from {t} limit 1").fetchone()
            for (t, c) in types
            if db.execute(f"select count(*) from {t}").fetchone()[0]
        }
    assert "garments" in tables and "listings" in tables
    assert not [k for k, v in types.items() if "BLOB" in v or v == ""]
    assert ("blob",) not in stored


def test_the_raw_key_is_all_that_is_stored_as_the_key(tmp_path):
    async def body():
        store = SqliteConversationStore(tmp_path / "c.db")
        await store.start()
        await store.append_message(conversation_key("conv-123", "s"), message("hi"))
        await store.close()

    asyncio.run(body())
    assert b"conv-123" not in (tmp_path / "c.db").read_bytes()


def test_use_before_start_is_a_programming_error(tmp_path):
    store = SqliteConversationStore(tmp_path / "c.db")
    with pytest.raises(RuntimeError, match="start"):
        asyncio.run(store.load("k"))


def test_a_database_failure_is_an_upstream_error(tmp_path):
    async def body():
        store = SqliteConversationStore(tmp_path / "c.db")
        await store.start()
        await store._engine.dispose()
        (tmp_path / "c.db").write_bytes(b"not a database" * 100)
        for suffix in ("-wal", "-shm"):
            (tmp_path / f"c.db{suffix}").unlink(missing_ok=True)
        try:
            await store.append_message("k", message("hi"))
        finally:
            await store.close()

    with pytest.raises(UpstreamError) as caught:
        asyncio.run(body())
    assert str(caught.value) == ""


def test_hmac_key_is_stable_hex_and_differs_per_secret_and_id():
    one = conversation_key("conv-1", "secret")
    assert one == conversation_key("conv-1", "secret")
    assert len(one) == 64 and int(one, 16) >= 0
    assert one != conversation_key("conv-1", "other")
    assert one != conversation_key("conv-2", "secret")
    assert "conv-1" not in one


# --- the report-to-rows helper ---


def _garment(garment_id, class_name="top"):
    return Garment(
        id=garment_id,
        class_name=class_name,
        score=0.9,
        box=Box(x1=0, y1=0, x2=10, y2=10),
        polygon=(),
        region="upper",
        association=Association(status="unknown", person=None, share=0, reason=""),
    )


def _match(rank, price="10"):
    return Match(
        listing=Listing(
            title=f"L{rank}",
            price=Decimal(price),
            currency="USD",
            merchant="M",
            thumbnail_url="https://t.example/x",
            link=f"https://shop.example/{rank}",
            position=rank,
        ),
        score=1 / rank,
        rank=rank,
    )


def _result(garment_id, matches=(), described=True, ranked=None, class_name="top"):
    return GarmentResult(
        garment=_garment(garment_id, class_name),
        description=Description(text=f"desc {garment_id}") if described else None,
        matches=tuple(matches),
        ranked=tuple(matches if ranked is None else ranked),
    )


def _person(index):
    return Person(index=index, box=Box(x1=0, y1=0, x2=10, y2=10), score=0.9)


def _report(people, unassigned):
    return MatchReport(
        people=tuple(
            PersonResult(person=_person(i), garments=tuple(g))
            for i, g in enumerate(people)
        ),
        unassigned=tuple(unassigned),
        notes=(),
        versions=Versions(
            segmenter="s", embedders=(), vlm_model="v", search_engine="e"
        ),
    )


def test_rows_from_a_report_label_people_and_set_statuses():
    ranked = [_match(r, str(10 * r)) for r in range(1, 8)]
    report = _report(
        [
            [
                _result("g1", ranked[:3], ranked=ranked),
                _result("g2", (), described=True, class_name="pants"),
            ],
            [_result("g3", (), described=False, class_name="bag")],
        ],
        [_result("g4", ranked[:1])],
    )

    garments, listings = rows_from_report(report)

    assert [(g.id, g.person_label, g.status) for g in garments] == [
        (1, "Person 1", "found"),
        (2, "Person 1", "not_found"),
        (3, "Person 2", "refused"),
        (4, "Other", "found"),
    ]
    assert [g.class_name for g in garments] == ["top", "pants", "bag", "top"]
    assert garments[0].description == "desc g1"
    assert garments[2].description is None
    assert garments[0].listing_ids == tuple(f"1-{r}" for r in range(1, 8))
    assert garments[1].listing_ids == ()
    assert len(listings) == 8
    first = listings[0]
    assert (first.id, first.rank, first.title, first.price, first.link) == (
        "1-1",
        1,
        "L1",
        Decimal(10),
        "https://shop.example/1",
    )
    assert len({x.id for x in listings}) == len(listings)
    assert set(garments[3].listing_ids) == {"4-1"}


def test_rows_fall_back_to_matches_when_ranked_is_absent():
    match = _match(1)
    result = GarmentResult(
        garment=_garment("g"), description=Description(text="d"), matches=(match,)
    )
    garments, listings = rows_from_report(_report([[result]], []))
    assert garments[0].status == "found" and [x.id for x in listings] == ["1-1"]


def test_an_empty_report_has_no_rows():
    assert rows_from_report(_report([], [])) == ((), ())


def test_report_rows_survive_the_store(make_store):
    ranked = [_match(r, str(10 * r)) for r in range(1, 5)]
    garments, listings = rows_from_report(
        _report([[_result("g1", ranked[:3], ranked=ranked)]], [])
    )

    async def body(store):
        await store.start_session("k", garments, listings, at(1))
        return await store.load("k")

    state = run_with(make_store, body)
    assert len(state.listings) == 4 and state.garments == garments


# --- hardening ---


def test_updated_at_never_moves_backwards(make_store):
    async def body(store):
        await store.append_message("k", message("late", 10))
        await store.append_message("k", message("older", 1))
        await store.set_budget(
            "k", Budget(garment_id=1, band_index=1, max_price=None), at(minutes=2)
        )
        await store.add_correction(
            "k", Correction(garment_id=1, text="x", at=at(minutes=3))
        )
        await store.save_listings("k", 1, [], "not_found", at(minutes=4))
        return (await store.load("k")).updated_at

    assert run_with(make_store, body) == at(minutes=10)


def test_start_session_with_an_older_time_keeps_updated_at(make_store):
    garments, listings = two_garments()

    async def body(store):
        await store.append_message("k", message("late", 10))
        await store.start_session("k", garments, listings, at(minutes=1))
        state = await store.load("k")
        return state.updated_at, state.session

    assert run_with(make_store, body) == (at(minutes=10), 1)


def test_duplicate_ids_fail_and_change_nothing(make_store):
    garments, listings = two_garments()

    async def body(store):
        await store.start_session("k", garments, listings, at(minutes=1))
        before = await store.load("k")
        failures = []
        for call in (
            store.start_session(
                "k", [garment(1, []), garment(1, [])], [], at(minutes=2)
            ),
            store.start_session(
                "k", [], [listing("9-1"), listing("9-1")], at(minutes=2)
            ),
            # 1-1 already belongs to garment 1
            store.save_listings("k", 2, [listing("1-1")], "found", at(minutes=2)),
            store.save_listings(
                "k", 2, [listing("2-5"), listing("2-5")], "found", at(minutes=2)
            ),
        ):
            try:
                await call
            except UpstreamError:
                failures.append(True)
        return failures, before, await store.load("k")

    failures, before, after = run_with(make_store, body)
    assert failures == [True] * 4
    assert after == before


def test_naive_times_come_back_as_utc(make_store):
    naive = datetime(2026, 12, 1, 12, 0)

    async def body(store):
        await store.append_message("k", ChatMessage(role="person", text="hi", at=naive))
        await store.add_correction("k", Correction(garment_id=1, text="x", at=naive))
        state = await store.load("k")
        return state, await store.purge(naive.replace(tzinfo=UTC))

    state, removed = run_with(make_store, body)
    assert state.messages[0].at == naive.replace(tzinfo=UTC)
    assert state.corrections[0].at == naive.replace(tzinfo=UTC)
    assert state.updated_at == naive.replace(tzinfo=UTC)
    assert removed == 0


def test_only_the_most_recent_messages_are_kept(make_store):
    async def body(store):
        for i in range(MAX_STORED_MESSAGES + 5):
            await store.append_message("k", message(f"m{i}", i))
        await store.append_message("other", message("mine"))
        return await store.load("k", 1000), await store.load("other")

    state, other = run_with(make_store, body)
    assert len(state.messages) == MAX_STORED_MESSAGES
    assert state.messages[0].text == "m5"
    assert state.messages[-1].text == f"m{MAX_STORED_MESSAGES + 4}"
    assert len(other.messages) == 1


def test_a_failed_start_does_not_leak_the_engine(tmp_path, monkeypatch):
    disposed = []
    original = AsyncEngine.dispose

    async def dispose(self, *args, **kwargs):
        disposed.append(True)
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(AsyncEngine, "dispose", dispose)
    (tmp_path / "c.db").write_bytes(b"not a database" * 100)
    store = SqliteConversationStore(tmp_path / "c.db")

    with pytest.raises(Exception):  # noqa: B017 - any setup failure
        asyncio.run(store.start())

    assert disposed == [True]
    assert store._engine is None


def test_load_reads_one_snapshot(tmp_path):
    garments, listings = two_garments()

    async def body():
        store = SqliteConversationStore(tmp_path / "c.db")
        await store.start()
        await store.start_session("k", garments, listings, at(minutes=1))
        states = await asyncio.gather(
            *[store.load("k") for _ in range(10)],
            *[
                store.start_session(
                    "k",
                    [garment(1, [f"1-{i}"])],
                    [listing(f"1-{i}")],
                    at(minutes=2 + i),
                )
                for i in range(1, 6)
            ],
        )
        await store.close()
        return [s for s in states if s is not None]

    for state in asyncio.run(body()):
        assert set(state.listings) == {i for g in state.garments for i in g.listing_ids}


# --- the shared suite again, for what the SQLite file tests above cover by hand


def test_concurrent_writes_on_every_store_do_not_fail(make_store):
    garments, listings = two_garments()

    async def body(store):
        await asyncio.gather(
            *[store.append_message("k", message(f"a{i}", i)) for i in range(20)],
            *[
                store.start_session(f"s{i}", garments, listings, at(minutes=i))
                for i in range(5)
            ],
        )
        return await store.load("k", 100)

    assert len(run_with(make_store, body).messages) == 20


def test_concurrent_new_sessions_on_one_key_are_numbered_once_each(make_store):
    garments, listings = two_garments()

    async def body(store):
        await asyncio.gather(
            *[
                store.start_session("k", garments, listings, at(minutes=i))
                for i in range(8)
            ]
        )
        return (await store.load("k")).session

    assert run_with(make_store, body) == 8


def test_load_reads_one_snapshot_on_every_store(make_store):
    garments, listings = two_garments()

    async def body(store):
        await store.start_session("k", garments, listings, at(minutes=1))
        states = await asyncio.gather(
            *[store.load("k") for _ in range(10)],
            *[
                store.start_session(
                    "k",
                    [garment(1, [f"1-{i}"])],
                    [listing(f"1-{i}")],
                    at(minutes=2 + i),
                )
                for i in range(1, 6)
            ],
        )
        return [s for s in states if s is not None]

    for state in run_with(make_store, body):
        assert set(state.listings) == {i for g in state.garments for i in g.listing_ids}


# --- Postgres only: the schema, and what a failing database does


pg_only = pytest.mark.skipif(TEST_DATABASE_URL is None, reason=NO_DATABASE)


async def _scalar(engine, sql):
    from sqlalchemy import text

    async with engine.connect() as connection:
        return (await connection.execute(text(sql))).all()


@pg_only
def test_postgres_forget_leaves_no_rows_in_any_matcher_table(migrated_test_database):
    garments, listings = two_garments()

    async def body():
        async with postgres_store(migrated_test_database) as (store, engine):
            await store.start_session("a", garments, listings, at(minutes=1))
            await store.append_message("a", message("hi", 2))
            await store.set_budget(
                "a", Budget(garment_id=1, band_index=1, max_price=None), at(3)
            )
            await store.add_correction(
                "a", Correction(garment_id=1, text="x", at=at(minutes=4))
            )
            await store.forget("a")
            counts = []
            for table in MATCHER_TABLES.split(", "):
                counts += await _scalar(engine, f"SELECT count(*) FROM {table}")
            return counts

    assert asyncio.run(body()) == [(0,)] * 7


@pg_only
def test_postgres_holds_no_bytes_and_not_the_raw_conversation_id(
    migrated_test_database,
):
    async def body():
        async with postgres_store(migrated_test_database) as (store, engine):
            await store.append_message(conversation_key("conv-123", "s"), message("hi"))
            types = await _scalar(
                engine,
                "SELECT data_type FROM information_schema.columns "
                "WHERE table_name LIKE 'matcher\\_%'",
            )
            keys = await _scalar(
                engine, "SELECT conversation_key FROM matcher_conversations"
            )
            return types, keys

    types, keys = asyncio.run(body())
    assert ("bytea",) not in types
    assert keys == [(conversation_key("conv-123", "s"),)]


@pg_only
def test_postgres_survives_a_restart(migrated_test_database):
    async def body():
        async with postgres_store(migrated_test_database) as (store, _):
            await store.append_message("k", message("before"))
        from coolhunter_api.infrastructure.pg_matcher_stores import SqlConversationStore
        from coolhunter_api.infrastructure.pg_stores import create_engine

        engine = create_engine(migrated_test_database)
        try:
            return await SqlConversationStore(engine).load("k")
        finally:
            await engine.dispose()

    assert [m.text for m in asyncio.run(body()).messages] == ["before"]


def test_a_database_failure_is_an_upstream_error_without_detail():
    from coolhunter_api.infrastructure.pg_matcher_stores import (
        SqlConversationStore,
        SqlQuotaStore,
    )
    from coolhunter_api.infrastructure.pg_stores import create_engine

    async def body():
        engine = create_engine("postgresql://u:secret-pw@127.0.0.1:1/db")
        try:
            for call in (
                SqlConversationStore(engine).append_message("k", message("hi")),
                SqlConversationStore(engine).load("k"),
                SqlQuotaStore(engine).reserve("p", 1, 5),
            ):
                with pytest.raises(UpstreamError) as caught:
                    await call
                assert "secret-pw" not in str(caught.value)
                assert caught.value.__cause__ is None
        finally:
            await engine.dispose()

    asyncio.run(body())
