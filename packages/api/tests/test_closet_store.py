"""The closet store's contract, run against the in-memory fake and against Postgres.

The Postgres runs need COOLHUNTER_TEST_DATABASE_URL: a throwaway database the
suite migrates and empties. Without it they skip.
"""

import asyncio
import os
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta

import pytest

START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
TODAY = date(2026, 12, 1)
LEASE = timedelta(minutes=5)
STUCK = timedelta(minutes=15)
TEST_DATABASE_URL = os.environ.get("COOLHUNTER_TEST_DATABASE_URL")
NO_DATABASE = "set COOLHUNTER_TEST_DATABASE_URL to a throwaway Postgres to run these"


# --- the store under test


@asynccontextmanager
async def _memory_store():
    from coolhunter_api.testing import InMemoryClosetStore

    yield InMemoryClosetStore()


@pytest.fixture(scope="session")
def migrated_database():
    from coolhunter_api.entrypoints.migrate import upgrade

    upgrade(TEST_DATABASE_URL)
    return TEST_DATABASE_URL


@asynccontextmanager
async def _postgres_store(url):
    from coolhunter_api.infrastructure.closet_store import SqlClosetStore
    from coolhunter_api.infrastructure.pg_stores import create_engine
    from sqlalchemy import text

    engine = create_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(text("TRUNCATE closet_garments, closet_settings"))
        yield SqlClosetStore(engine)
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
def store(request):
    """A factory: `async with store() as closet`."""
    if request.param == "memory":
        return _memory_store
    url = request.getfixturevalue("migrated_database")
    return lambda: _postgres_store(url)


def run(store, scenario):
    async def go():
        async with store() as closet:
            return await scenario(closet)

    return asyncio.run(go())


def _garment(garment_id, minutes=0, reading="reserved"):
    from coolhunter_api.domain.closet import Garment

    return Garment(
        id=garment_id, reading=reading, created_at=START + timedelta(minutes=minutes)
    )


def _many(prefix, count):
    return [_garment(f"{prefix}-{n:03d}") for n in range(count)]


async def _reserve(closet, user_key, garments, today=TODAY, *, daily=100, limit=200):
    await closet.reserve(user_key, garments, today, daily=daily, closet=limit)


def _reading(value):
    return lambda garment: garment.model_copy(update={"reading": value})


def _checked(garment):
    owner = garment.owner.model_copy(update={"checked": True})
    return garment.model_copy(update={"owner": owner})


async def _queued(closet, user_key, *ids, now=START):
    await _reserve(closet, user_key, [_garment(i) for i in ids])
    await closet.mark_queued(user_key, ids, now, STUCK)


async def _raises(error, call):
    try:
        await call
    except error:
        return True
    return False


# --- the contract


def test_the_store_implements_its_port(store):
    from coolhunter_api.application import ports

    async def scenario(closet):
        return isinstance(closet, ports.ClosetStore)

    assert run(store, scenario)


def test_garments_are_listed_oldest_first_and_come_back_whole(store):
    from coolhunter_api.domain.closet import (
        Answer,
        Garment,
        GarmentColour,
        Kind,
        Look,
        Owner,
    )

    full = Garment(
        id="full",
        reading="ready",
        kind=Kind(family="bottoms", type="jeans"),
        look=Look(
            colors=(GarmentColour(name="navy", lab=(12.5, 3.0, -20.25), share=0.75),),
            pattern="plain",
            details=("zip",),
            material="denim",
        ),
        owner=Owner(still_wears=Answer(value=True, asked_on=TODAY), checked=True),
        corrected=("look.pattern",),
        cutout="closet/a/full",
        created_at=START + timedelta(minutes=5),
    )

    async def scenario(closet):
        await _reserve(closet, "a", [full])
        await _reserve(closet, "a", [_garment("older")])
        return await closet.garments("a"), await closet.garment("a", "full")

    listed, one = run(store, scenario)
    assert [g.id for g in listed] == ["older", "full"]
    assert listed[1] == one == full


def test_one_person_never_reaches_anothers_garment(store):
    from coolhunter_api.platform.errors import GarmentNotFound

    async def scenario(closet):
        await _reserve(closet, "a", [_garment("mine")])
        refused = [
            await _raises(GarmentNotFound, call)
            for call in (
                closet.garment("b", "mine"),
                closet.mutate("b", {"mine": _reading("failed")}),
                closet.delete("b", "mine"),
                closet.mark_queued("b", ["mine"], START, STUCK),
            )
        ]
        return (
            refused,
            await closet.garments("b"),
            await closet.stuck("b", START + timedelta(days=1)),
            await closet.garment("a", "mine"),
        )

    refused, theirs, stuck, kept = run(store, scenario)
    assert refused == [True] * 4
    assert theirs == () and stuck == frozenset()
    assert kept == _garment("mine")


def test_mutate_returns_the_changed_garments(store):
    async def scenario(closet):
        await _reserve(closet, "a", [_garment("one"), _garment("two")])
        changed = await closet.mutate(
            "a", {"two": _reading("failed"), "one": _reading("ready")}
        )
        return changed, await closet.garments("a")

    changed, listed = run(store, scenario)
    assert [(g.id, g.reading) for g in changed] == [
        ("two", "failed"),
        ("one", "ready"),
    ]
    assert [(g.id, g.reading) for g in listed] == [("one", "ready"), ("two", "failed")]


def test_mutate_is_all_or_none(store):
    from coolhunter_api.platform.errors import GarmentNotFound, InvalidGarmentChange

    def refuse(garment):
        raise InvalidGarmentChange("unknown colour")

    async def scenario(closet):
        await _reserve(closet, "a", [_garment("a-1"), _garment("a-2")])
        await _reserve(closet, "b", [_garment("b-1")])
        foreign = await _raises(
            GarmentNotFound,
            closet.mutate("a", {"a-1": _reading("failed"), "b-1": _reading("failed")}),
        )
        refused = await _raises(
            InvalidGarmentChange,
            closet.mutate("a", {"a-1": _reading("failed"), "a-2": refuse}),
        )
        return (
            foreign,
            refused,
            await closet.garments("a"),
            await closet.garments("b"),
        )

    foreign, refused, mine, theirs = run(store, scenario)
    assert foreign and refused
    assert [g.reading for g in (*mine, *theirs)] == ["reserved"] * 3


def test_two_changes_at_once_both_survive(store):
    def answer(garment):
        owner = garment.owner.model_copy(update={"checked": True})
        return garment.model_copy(update={"owner": owner})

    async def scenario(closet):
        await _reserve(closet, "a", [_garment("one")])
        await asyncio.gather(
            closet.mutate("a", {"one": answer}),
            closet.mutate("a", {"one": _reading("ready")}),
        )
        return await closet.garment("a", "one")

    garment = run(store, scenario)
    assert garment.owner.checked and garment.reading == "ready"


def test_daily_limit_counts_deleted_garments(store):
    from coolhunter_api.platform.errors import DailyLimitReached

    async def scenario(closet):
        await _reserve(closet, "a", _many("first", 100))
        for garment in await closet.garments("a"):
            await closet.delete("a", garment.id)
        refused = await _raises(
            DailyLimitReached, _reserve(closet, "a", [_garment("over")])
        )
        empty = await closet.garments("a")
        await _reserve(closet, "b", [_garment("b-1")])
        await _reserve(closet, "a", [_garment("next")], TODAY + timedelta(days=1))
        return refused, empty, await closet.garments("a")

    refused, empty, after = run(store, scenario)
    assert refused and empty == ()
    assert [g.id for g in after] == ["next"]


def test_a_refused_reservation_adds_nothing_and_costs_nothing(store):
    from coolhunter_api.platform.errors import DailyLimitReached

    async def scenario(closet):
        refused = await _raises(
            DailyLimitReached, _reserve(closet, "a", _many("x", 3), daily=2)
        )
        nothing = await closet.garments("a")
        await _reserve(closet, "a", _many("y", 2), daily=2)
        return refused, nothing, len(await closet.garments("a"))

    assert run(store, scenario) == (True, (), 2)


def test_closet_limit(store):
    from coolhunter_api.platform.errors import ClosetFull

    async def scenario(closet):
        await _reserve(closet, "a", _many("x", 200), daily=1000)
        refused = await _raises(
            ClosetFull, _reserve(closet, "a", [_garment("over")], daily=1000)
        )
        await _reserve(closet, "b", [_garment("b-1")])
        return refused, len(await closet.garments("a"))

    assert run(store, scenario) == (True, 200)


@pytest.mark.parametrize("limits", [{"daily": 5}, {"limit": 5}])
def test_two_reservations_at_once_cannot_pass_the_limit(store, limits):
    from coolhunter_api.platform.errors import ClosetFull, DailyLimitReached

    async def scenario(closet):
        results = await asyncio.gather(
            _reserve(closet, "a", _many("x", 3), **limits),
            _reserve(closet, "a", _many("y", 3), **limits),
            return_exceptions=True,
        )
        refused = [r for r in results if isinstance(r, (ClosetFull, DailyLimitReached))]
        return len(refused), len(await closet.garments("a"))

    assert run(store, scenario) == (1, 3)


async def _retake(closet, user_key, old_id, new_id, *, daily=1000, limit=200):
    await closet.reserve(
        user_key,
        [_garment(new_id)],
        TODAY,
        daily=daily,
        closet=limit,
        replaces=old_id,
    )


def test_a_retake_fits_in_a_full_closet(store):
    async def scenario(closet):
        await _reserve(closet, "a", _many("x", 200), daily=1000)
        await _retake(closet, "a", "x-000", "again")
        return {g.id for g in await closet.garments("a")}

    ids = run(store, scenario)
    assert len(ids) == 200
    assert "again" in ids and "x-000" not in ids


def test_a_retake_counts_toward_the_daily_limit_and_refusal_keeps_the_old(store):
    from coolhunter_api.platform.errors import DailyLimitReached

    async def scenario(closet):
        await _reserve(closet, "a", [_garment("old")], daily=2)
        await _retake(closet, "a", "old", "second", daily=2)
        refused = await _raises(
            DailyLimitReached, _retake(closet, "a", "second", "third", daily=2)
        )
        return refused, [g.id for g in await closet.garments("a")]

    assert run(store, scenario) == (True, ["second"])


@pytest.mark.parametrize("old_id", ["theirs", "unknown"])
def test_a_retake_of_a_garment_that_is_not_yours_is_refused(store, old_id):
    from coolhunter_api.platform.errors import GarmentNotFound

    async def scenario(closet):
        await _reserve(closet, "a", [_garment("mine")])
        await _reserve(closet, "b", [_garment("theirs")])
        refused = await _raises(
            GarmentNotFound, _retake(closet, "a", old_id, "new", daily=2)
        )
        # the refusal cost nothing
        await _reserve(closet, "a", [_garment("later", minutes=1)], daily=2)
        return (
            refused,
            [g.id for g in await closet.garments("a")],
            [g.id for g in await closet.garments("b")],
        )

    assert run(store, scenario) == (True, ["mine", "later"], ["theirs"])


def test_two_retakes_of_one_garment_at_once_do_not_both_succeed(store):
    from coolhunter_api.platform.errors import GarmentNotFound

    async def scenario(closet):
        await _reserve(closet, "a", [_garment("old")])
        results = await asyncio.gather(
            _retake(closet, "a", "old", "one"),
            _retake(closet, "a", "old", "two"),
            return_exceptions=True,
        )
        refused = [r for r in results if isinstance(r, GarmentNotFound)]
        return len(refused), len(await closet.garments("a"))

    assert run(store, scenario) == (1, 1)


def _keep_checked(old, new):
    return new.model_copy(update={"owner": old.owner})


def test_a_retake_builds_the_new_garment_from_the_old_as_stored(store):
    async def scenario(closet):
        await _reserve(closet, "a", [_garment("old")])
        await closet.mutate("a", {"old": _checked})
        await closet.reserve(
            "a",
            [_garment("new")],
            TODAY,
            daily=100,
            closet=200,
            replaces="old",
            carry=_keep_checked,
        )
        return await closet.garments("a")

    (garment,) = run(store, scenario)
    assert (garment.id, garment.owner.checked) == ("new", True)


def test_an_answer_saved_during_a_retake_is_carried_or_refused(store):
    from coolhunter_api.platform.errors import GarmentNotFound

    async def scenario(closet):
        await _reserve(closet, "a", [_garment("old")])
        retake, answer = await asyncio.gather(
            closet.reserve(
                "a",
                [_garment("new")],
                TODAY,
                daily=100,
                closet=200,
                replaces="old",
                carry=_keep_checked,
            ),
            closet.mutate("a", {"old": _checked}),
            return_exceptions=True,
        )
        return retake, answer, await closet.garments("a")

    retake, answer, (garment,) = run(store, scenario)
    assert retake is None
    # saved before the replacement and carried over, or refused: never dropped
    assert garment.owner.checked is not isinstance(answer, GarmentNotFound)


def test_a_retake_that_carry_refuses_changes_nothing_and_costs_nothing(store):
    def refuse(old, new):
        raise LookupError

    async def scenario(closet):
        await _reserve(closet, "a", [_garment("old")], daily=2)
        refused = await _raises(
            LookupError,
            closet.reserve(
                "a",
                [_garment("new")],
                TODAY,
                daily=2,
                closet=200,
                replaces="old",
                carry=refuse,
            ),
        )
        await _reserve(closet, "a", [_garment("later", minutes=1)], daily=2)
        return refused, [g.id for g in await closet.garments("a")]

    assert run(store, scenario) == (True, ["old", "later"])


@pytest.mark.parametrize(
    "options",
    [
        {"carry": _keep_checked},
        {"replaces": "old", "carry": lambda old, new: old},
    ],
    ids=["without replaces", "another id"],
)
def test_carry_is_only_for_the_new_garment_of_a_retake(store, options):
    async def scenario(closet):
        await _reserve(closet, "a", [_garment("old")])
        refused = await _raises(
            ValueError,
            closet.reserve(
                "a", [_garment("new")], TODAY, daily=100, closet=200, **options
            ),
        )
        return refused, [g.id for g in await closet.garments("a")]

    assert run(store, scenario) == (True, ["old"])


@pytest.mark.parametrize("count", [0, 2])
def test_a_retake_takes_exactly_one_new_garment(store, count):
    async def scenario(closet):
        await _reserve(closet, "a", [_garment("old")])
        refused = await _raises(
            ValueError,
            closet.reserve(
                "a", _many("n", count), TODAY, daily=100, closet=200, replaces="old"
            ),
        )
        return refused, [g.id for g in await closet.garments("a")]

    assert run(store, scenario) == (True, ["old"])


def test_claim_once(store):
    async def scenario(closet):
        await _queued(closet, "a", "one")
        first = await closet.claim("one", START, lease=LEASE, at_once=3)
        busy = await closet.claim(
            "one", START + LEASE - timedelta(seconds=1), lease=LEASE, at_once=3
        )
        again = await closet.claim("one", START + LEASE, lease=LEASE, at_once=3)
        return first, busy, again

    first, busy, again = run(store, scenario)
    assert (first.user_key, first.garment.id, first.attempt) == ("a", "one", 1)
    assert first.garment.reading == "queued"
    assert busy == "busy"
    assert again.attempt == 2


def test_claim_gone(store):
    async def scenario(closet):
        await _queued(closet, "a", "ready", "deleted", "failed", "retake")
        await _reserve(closet, "a", [_garment("reserved")])
        await closet.mutate(
            "a",
            {
                "ready": _reading("ready"),
                "failed": _reading("failed"),
                "retake": _reading("needs_retake"),
            },
        )
        await closet.delete("a", "deleted")
        return [
            await closet.claim(garment_id, START, lease=LEASE, at_once=3)
            for garment_id in (
                "unknown",
                "ready",
                "deleted",
                "failed",
                "retake",
                "reserved",
            )
        ]

    assert run(store, scenario) == ["gone"] * 6


def test_three_at_once_across_people(store):
    async def scenario(closet):
        ids = {"a": "one", "b": "two", "c": "three", "d": "four"}
        for user_key, garment_id in ids.items():
            await _queued(closet, user_key, garment_id)
        results = await asyncio.gather(
            *(closet.claim(i, START, lease=LEASE, at_once=3) for i in ids.values())
        )
        waiting = [i for i, r in zip(ids.values(), results) if r == "busy"]
        taken = [i for i, r in zip(ids.values(), results) if r != "busy"]
        await closet.release(taken[0])
        later = await closet.claim(waiting[0], START, lease=LEASE, at_once=3)
        return len(waiting), later

    waiting, later = run(store, scenario)
    assert waiting == 1
    assert later != "busy" and later.attempt == 1


def test_an_expired_lease_no_longer_counts(store):
    async def scenario(closet):
        await _queued(closet, "a", "one", "two")
        await closet.claim("one", START, lease=LEASE, at_once=1)
        busy = await closet.claim("two", START, lease=LEASE, at_once=1)
        later = await closet.claim("two", START + LEASE, lease=LEASE, at_once=1)
        return busy, later.attempt

    assert run(store, scenario) == ("busy", 1)


def test_mark_queued(store):
    async def scenario(closet):
        await _reserve(closet, "a", [_garment("one"), _garment("done")])
        await closet.mutate("a", {"done": _reading("ready")})
        first = await closet.mark_queued("a", ["one", "done"], START, STUCK)
        state = (await closet.garment("a", "one")).reading
        soon = await closet.mark_queued(
            "a", ["one"], START + timedelta(minutes=1), STUCK
        )
        late = await closet.mark_queued(
            "a", ["one"], START + timedelta(minutes=16), STUCK
        )
        after = await closet.mark_queued(
            "a", ["one"], START + timedelta(minutes=17), STUCK
        )
        return first, state, soon, late, after

    assert run(store, scenario) == (("one",), "queued", (), ("one",), ())


def test_queuing_a_stuck_garment_again_starts_its_attempts_over(store):
    async def scenario(closet):
        await _queued(closet, "a", "one")
        now = START
        for _ in range(4):
            await closet.claim("one", now, lease=LEASE, at_once=3)
            now += LEASE
        await closet.release("one")
        # not stuck yet, so nothing is queued and the count stands
        await closet.mark_queued("a", ["one"], START + timedelta(minutes=1), STUCK)
        fifth = await closet.claim("one", now, lease=LEASE, at_once=3)
        await closet.release("one")
        again = await closet.mark_queued("a", ["one"], now, STUCK)
        first = await closet.claim("one", now, lease=LEASE, at_once=3)
        return fifth.attempt, again, first.attempt

    assert run(store, scenario) == (5, ("one",), 1)


def test_mark_queued_with_one_unknown_id_queues_nothing(store):
    from coolhunter_api.platform.errors import GarmentNotFound

    async def scenario(closet):
        await _reserve(closet, "a", [_garment("one")])
        refused = await _raises(
            GarmentNotFound, closet.mark_queued("a", ["one", "nope"], START, STUCK)
        )
        return refused, (await closet.garment("a", "one")).reading

    assert run(store, scenario) == (True, "reserved")


def test_stuck_names_only_long_queued_garments(store):
    async def scenario(closet):
        await _queued(closet, "a", "old")
        await _queued(closet, "a", "new", now=START + timedelta(minutes=10))
        await _reserve(closet, "a", [_garment("reserved")])
        return await closet.stuck("a", START + timedelta(minutes=5))

    assert run(store, scenario) == frozenset({"old"})


def test_stale_lists_unfinished_garments_of_everyone(store):
    async def scenario(closet):
        await _reserve(closet, "a", [_garment("left"), _garment("fresh", minutes=60)])
        await _reserve(closet, "a", [_garment("requeued")])
        await _queued(closet, "b", "waiting", "done")
        await closet.mark_queued("a", ["requeued"], START + timedelta(hours=1), STUCK)
        await closet.mutate("b", {"done": _reading("ready")})
        return await closet.stale(START + timedelta(minutes=30))

    stale = run(store, scenario)
    assert sorted((user_key, g.id) for user_key, g in stale) == [
        ("a", "left"),
        ("b", "waiting"),
    ]


def test_existing_names_the_ids_that_have_a_row(store):
    async def scenario(closet):
        await _reserve(closet, "a", [_garment("one")])
        await _reserve(closet, "b", [_garment("two")])
        return (
            await closet.existing(["one", "two", "three"]),
            await closet.existing([]),
        )

    assert run(store, scenario) == (frozenset({"one", "two"}), frozenset())


def test_settings_start_empty_and_keep_changes(store):
    from coolhunter_api.application.ports import ClosetSettings

    def keep(settings):
        return settings.model_copy(
            update={
                "keep_pictures": True,
                "pictures_wording": 1,
                "pictures_answered_at": START,
            }
        )

    def hide(settings):
        return settings.model_copy(update={"roles": {**settings.roles, "bag": False}})

    async def scenario(closet):
        empty = await closet.settings("a")
        await asyncio.gather(
            closet.change_settings("a", keep), closet.change_settings("a", hide)
        )
        # a reservation shares the row and leaves the answers alone
        await _reserve(closet, "a", [_garment("one")])
        return empty, await closet.settings("a"), await closet.settings("b")

    empty, kept, other = run(store, scenario)
    assert empty == other == ClosetSettings()
    assert kept == ClosetSettings(
        keep_pictures=True,
        pictures_wording=1,
        pictures_answered_at=START,
        roles={"bag": False},
    )


def test_changing_settings_does_not_reset_the_daily_count(store):
    from coolhunter_api.platform.errors import DailyLimitReached

    async def scenario(closet):
        await _reserve(closet, "a", [_garment("one")], daily=1)
        await closet.change_settings(
            "a", lambda s: s.model_copy(update={"keep_pictures": False})
        )
        return await _raises(
            DailyLimitReached, _reserve(closet, "a", [_garment("two")], daily=1)
        )

    assert run(store, scenario)


def test_forget_removes_garments_and_settings(store):
    from coolhunter_api.application.ports import ClosetSettings

    async def scenario(closet):
        for user_key in ("a", "b"):
            await _reserve(closet, user_key, [_garment(f"{user_key}-1")])
            await closet.change_settings(
                user_key, lambda s: s.model_copy(update={"keep_pictures": True})
            )
        await closet.forget("a")
        await closet.forget("a")
        return (
            await closet.garments("a"),
            await closet.settings("a"),
            len(await closet.garments("b")),
            (await closet.settings("b")).keep_pictures,
        )

    assert run(store, scenario) == ((), ClosetSettings(), 1, True)


def test_forgetting_does_not_reset_the_daily_count(store):
    from coolhunter_api.platform.errors import DailyLimitReached

    async def scenario(closet):
        await _reserve(closet, "a", [_garment("one")], daily=1)
        await closet.forget("a")
        refused = await _raises(
            DailyLimitReached, _reserve(closet, "a", [_garment("two")], daily=1)
        )
        await _reserve(
            closet, "a", [_garment("next")], TODAY + timedelta(days=1), daily=1
        )
        return refused, [g.id for g in await closet.garments("a")]

    assert run(store, scenario) == (True, ["next"])


def test_purge_settings_removes_only_emptied_rows_from_before_today(store):
    from coolhunter_api.application.ports import ClosetSettings
    from coolhunter_api.platform.errors import DailyLimitReached

    tomorrow = TODAY + timedelta(days=1)

    async def scenario(closet):
        # forgotten, with yesterday's count
        await _reserve(closet, "gone", [_garment("one")], daily=1)
        await closet.forget("gone")
        # forgotten today: the count still limits
        await _reserve(closet, "today", [_garment("two")], tomorrow, daily=1)
        await closet.forget("today")
        # an old count, but something the person said
        await _reserve(closet, "said", [_garment("three")])
        await closet.change_settings(
            "said", lambda s: s.model_copy(update={"keep_pictures": False})
        )
        first = await closet.purge_settings(tomorrow)
        again = await closet.purge_settings(tomorrow)
        refused = await _raises(
            DailyLimitReached,
            _reserve(closet, "today", [_garment("four")], tomorrow, daily=1),
        )
        return (
            first,
            again,
            refused,
            await closet.settings("said"),
            [g.id for g in await closet.garments("said")],
        )

    assert run(store, scenario) == (
        1,
        0,
        True,
        ClosetSettings(keep_pictures=False),
        ["three"],
    )


def test_purge_settings_takes_empty_to_mean_nothing_stored(store):
    from coolhunter_api.application.ports import ClosetSettings

    tomorrow = TODAY + timedelta(days=1)

    async def scenario(closet):
        # said, with every answer back at its default: still stored in full
        for user_key in ("said", "also-said"):
            await closet.change_settings(user_key, lambda s: s)
        # said, then forgotten, with no count at all
        await closet.change_settings(
            "gone", lambda s: s.model_copy(update={"keep_pictures": True})
        )
        await closet.forget("gone")
        # never seen
        await closet.forget("nobody")
        return (
            await closet.purge_settings(tomorrow),
            await closet.purge_settings(tomorrow),
            await closet.settings("gone"),
        )

    assert run(store, scenario) == (1, 0, ClosetSettings())


@pytest.mark.skipif(TEST_DATABASE_URL is None, reason=NO_DATABASE)
def test_an_unreadable_record_says_nothing_about_itself(migrated_database):
    from coolhunter_api.infrastructure.pg_stores import create_engine
    from coolhunter_api.platform.errors import UpstreamError
    from sqlalchemy import text

    async def scenario(closet):
        await _reserve(closet, "a", [_garment("one")])
        engine = create_engine(migrated_database)
        try:
            async with engine.begin() as connection:
                await connection.execute(
                    text(
                        "UPDATE closet_garments SET garment ="
                        " jsonb_set(garment, '{reading}', '\"SENTINEL-7c1\"')"
                    )
                )
        finally:
            await engine.dispose()
        try:
            await closet.garment("a", "one")
        except UpstreamError as error:
            return str(error), error.__cause__, error.__suppress_context__

    assert run(lambda: _postgres_store(migrated_database), scenario) == ("", None, True)
