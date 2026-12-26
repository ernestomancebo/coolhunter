"""Who may upload where: reserving, checking a link, queuing and retaking."""

import asyncio
from datetime import UTC, date, datetime, timedelta

import pytest
import structlog
from coolhunter_api.application.closet_intake import ClosetIntake, Reservation
from coolhunter_api.application.ports import cutout_path, upload_path
from coolhunter_api.domain.closet import (
    Answer,
    GarmentColour,
    Kind,
    Look,
    Owner,
)
from coolhunter_api.platform.errors import (
    ClosetFull,
    DailyLimitReached,
    DomainRuleViolation,
    GarmentNotFound,
    InvalidGarmentChange,
    UpstreamError,
)
from coolhunter_api.testing import InMemoryClosetFiles, InMemoryClosetStore

ALICE = "a" * 64
BOB = "b" * 64
ID = "0b6f7c1e-3a8e-4bb5-9a43-4f0cbb7d1f52"
START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.current = START

    def now(self) -> datetime:
        return self.current


class Closet:
    def __init__(self, **limits):
        self.clock = Clock()
        self.store = InMemoryClosetStore()
        self.files = InMemoryClosetFiles()
        self.intake = ClosetIntake(self.store, self.files, self.clock, **limits)

    async def one(self, user_key=ALICE):
        (reservation,) = await self.intake.reserve(user_key, 1)
        return reservation

    async def set(self, user_key, garment_id, **changes):
        await self.store.mutate(
            user_key, {garment_id: lambda g: g.model_copy(update=changes)}
        )

    async def with_files(self, user_key, **changes):
        reservation = await self.one(user_key)
        self.files.put_photo(user_key, reservation.id, b"photo")
        await self.files.save_cutout(user_key, reservation.id, b"cutout")
        await self.set(user_key, reservation.id, **changes)
        return reservation

    async def snapshot(self, user_key):
        prefixes = (f"closet-uploads/{user_key}/", f"closet/{user_key}/")
        return (
            await self.store.garments(user_key),
            {
                path: content
                for path, content in (
                    *((p, c) for p, (c, _) in self.files.photos.items()),
                    *self.files.cutouts.items(),
                )
                if path.startswith(prefixes)
            },
        )


def run(scenario, **limits):
    return asyncio.run(scenario(Closet(**limits)))


async def refused(error, call):
    with pytest.raises(error) as refusal:
        await call
    return str(refusal.value)


# --- reserving


def test_reserve_returns_the_servers_ids_and_paths():
    async def scenario(closet):
        reservations = await closet.intake.reserve(ALICE, 40)
        stored = await closet.store.garments(ALICE)
        return reservations, stored

    reservations, stored = run(scenario)
    assert len({r.id for r in reservations}) == 40
    assert all(isinstance(r, Reservation) for r in reservations)
    assert all(r.upload_path == upload_path(ALICE, r.id) for r in reservations)
    assert {g.id for g in stored} == {r.id for r in reservations}
    assert all(g.reading == "reserved" and g.created_at == START for g in stored)


@pytest.mark.parametrize("count", [-1, 0, 41])
def test_reserve_41_or_0_is_refused(count):
    async def scenario(closet):
        await refused(DomainRuleViolation, closet.intake.reserve(ALICE, count))
        return await closet.store.garments(ALICE)

    assert run(scenario) == ()


def test_the_daily_limit_is_a_hundred_and_the_day_is_utc():
    async def scenario(closet):
        for count in (40, 40, 20):
            await closet.intake.reserve(ALICE, count)
        await refused(DailyLimitReached, closet.intake.reserve(ALICE, 1))
        closet.clock.current = START + timedelta(days=1)
        await closet.intake.reserve(ALICE, 1)

    run(scenario)


def test_the_closet_holds_two_hundred():
    async def scenario(closet):
        for day in range(5):
            closet.clock.current = START + timedelta(days=day)
            await closet.intake.reserve(ALICE, 40)
        await refused(ClosetFull, closet.intake.reserve(ALICE, 1))

    run(scenario)


def test_the_day_follows_the_clocks_instant_not_its_zone():
    async def scenario(closet):
        closet.clock.current = START.astimezone(tz=None)
        await closet.intake.reserve(ALICE, 1)
        return closet.store._reserved[ALICE][0]

    assert run(scenario) == date(2026, 12, 1)


# --- who may upload where


@pytest.mark.parametrize(
    "path",
    [
        f"closet-uploads/{BOB}/{ID}",
        f"closet-uploads/{ALICE}/../{BOB}/{ID}",
        f"closet-uploads/{ALICE}%2F{ID}",
        f"closet-uploads/{ALICE}/{ID.upper()}",
        f"Closet-Uploads/{ALICE}/{ID}",
        f"closet-uploads/{ALICE}/x/{ID}",
        f"closet-uploads/{ALICE}/{ID}\n",
        f"closet/{ALICE}/{ID}",
        f"selfies/{ALICE}/{ID}",
        f"/closet-uploads/{ALICE}/{ID}",
        "",
    ],
)
def test_may_upload_refuses(path):
    async def scenario(closet):
        # both people hold a reservation under this very id, so only the path
        # can be what refuses
        closet.intake = ClosetIntake(
            closet.store, closet.files, closet.clock, new_id=lambda: ID
        )
        await closet.one(ALICE)
        closet.store._rows[f"bob-{ID}"] = closet.store._rows[ID].__class__(
            BOB, closet.store._rows[ID].garment
        )
        closet.files.put_photo(BOB, ID, b"bob")
        before = await closet.snapshot(BOB)
        message = await refused(GarmentNotFound, closet.intake.may_upload(ALICE, path))
        assert await closet.snapshot(BOB) == before
        return message

    assert run(scenario) == "no such garment"


def test_may_upload_refuses_queued_ready_deleted_and_foreign_garments():
    async def scenario(closet):
        queued, ready, deleted, retake, failed = await closet.intake.reserve(ALICE, 5)
        await closet.intake.queue(ALICE, [queued.id])
        await closet.set(ALICE, ready.id, reading="ready")
        await closet.set(ALICE, retake.id, reading="needs_retake")
        await closet.set(ALICE, failed.id, reading="failed")
        await closet.store.delete(ALICE, deleted.id)
        theirs = await closet.with_files(BOB)
        before = await closet.snapshot(BOB)
        messages = {
            await refused(GarmentNotFound, closet.intake.may_upload(ALICE, path))
            for path in (
                queued.upload_path,
                ready.upload_path,
                deleted.upload_path,
                retake.upload_path,
                failed.upload_path,
                theirs.upload_path,
                upload_path(ALICE, theirs.id),
                upload_path(ALICE, ID),
            )
        }
        assert await closet.snapshot(BOB) == before
        return messages

    # one answer for all of them, so it tells nothing about anyone's garment
    assert run(scenario) == {"no such garment"}


def test_may_upload_refuses_a_reservation_that_already_has_its_photo():
    async def scenario(closet):
        reservation = await closet.one()
        theirs = await closet.with_files(BOB)
        closet.files.put_photo(ALICE, reservation.id, b"photo")
        before = await closet.snapshot(BOB)
        message = await refused(
            GarmentNotFound,
            closet.intake.may_upload(ALICE, reservation.upload_path),
        )
        assert await closet.snapshot(BOB) == before
        assert theirs.id != reservation.id
        return message

    assert run(scenario) == "no such garment"


def test_may_upload_accepts_a_fresh_reservation():
    async def scenario(closet):
        reservation = await closet.one()
        return await closet.intake.may_upload(ALICE, reservation.upload_path)

    assert run(scenario) is None


# --- queuing


def test_queue_returns_the_ids_that_need_a_message():
    async def scenario(closet):
        first, second = await closet.intake.reserve(ALICE, 2)
        sent = await closet.intake.queue(ALICE, [first.id, second.id])
        again = await closet.intake.queue(ALICE, [first.id])
        closet.clock.current = START + timedelta(minutes=16)
        stuck = await closet.intake.queue(ALICE, [first.id])
        return (first.id, second.id), sent, again, stuck

    ids, sent, again, stuck = run(scenario)
    assert sent == ids
    assert again == ()
    assert stuck == (ids[0],)


def test_queue_with_one_foreign_id_queues_nothing():
    async def scenario(closet):
        mine = await closet.one(ALICE)
        theirs = await closet.with_files(BOB)
        before = await closet.snapshot(BOB)
        message = await refused(
            GarmentNotFound, closet.intake.queue(ALICE, [mine.id, theirs.id])
        )
        assert await closet.snapshot(BOB) == before
        assert theirs.id not in message
        return await closet.store.garment(ALICE, mine.id)

    assert run(scenario).reading == "reserved"


# --- retaking


ANSWERS = Owner(
    still_wears=Answer(value=True, asked_on=date(2026, 12, 1)),
    fit=Answer(value="poor", asked_on=date(2026, 12, 1)),
    keep_anyway=True,
    checked=True,
)
FIXED_LOOK = Look(
    colors=(GarmentColour(name="navy", lab=(12.5, 3.0, -20.25), share=1.0),),
    pattern="striped",
    material="denim",
    details=("zip",),
)


def test_retake_gives_a_new_id_copies_answers_and_removes_the_old_row():
    async def scenario(closet):
        old = await closet.with_files(
            ALICE,
            reading="needs_retake",
            retake_reason="too_alike",
            owner=ANSWERS,
            kind=Kind(family="bottoms", type="jeans"),
            look=FIXED_LOOK,
            corrected=("kind.type", "look.colors", "look.pattern"),
            status="candidate",
        )
        other = await closet.with_files(BOB)
        before = await closet.snapshot(BOB)
        closet.clock.current = START + timedelta(hours=1)
        new = await closet.intake.retake(ALICE, old.id, is_print=False)
        assert await closet.snapshot(BOB) == before
        await closet.intake.may_upload(ALICE, new.upload_path)
        await refused(GarmentNotFound, closet.intake.may_upload(ALICE, old.upload_path))
        return old, other, new, await closet.snapshot(ALICE)

    old, _, new, (garments, stored) = run(scenario)
    assert new.id != old.id
    assert new.upload_path == upload_path(ALICE, new.id)
    assert stored == {}
    (garment,) = garments
    assert garment.id == new.id
    assert (garment.reading, garment.retake_reason, garment.cutout) == (
        "reserved",
        None,
        None,
    )
    assert garment.created_at == START + timedelta(hours=1)
    assert garment.status == "candidate"
    assert garment.owner == ANSWERS.model_copy(update={"checked": False})
    assert garment.corrected == ("kind.type", "look.colors", "look.pattern")
    assert garment.kind == Kind(family="bottoms", type="jeans")
    assert garment.look == Look(colors=FIXED_LOOK.colors, pattern="striped")
    assert garment.allow_print is False


def test_a_retake_leaves_behind_what_only_the_old_photo_said():
    async def scenario(closet):
        old = await closet.with_files(
            ALICE,
            reading="failed",
            kind=Kind(family="bottoms", type="jeans"),
            look=FIXED_LOOK,
        )
        await closet.intake.retake(ALICE, old.id, is_print=False)
        (garment,) = await closet.store.garments(ALICE)
        return garment

    garment = run(scenario)
    assert (garment.kind, garment.look, garment.corrected) == (Kind(), Look(), ())


@pytest.mark.parametrize("reading", ["reserved", "queued", "ready"])
def test_retake_only_for_needs_retake_or_failed(reading):
    async def scenario(closet):
        old = await closet.with_files(ALICE, reading=reading)
        before = await closet.snapshot(ALICE)
        await refused(
            InvalidGarmentChange,
            closet.intake.retake(ALICE, old.id, is_print=False),
        )
        assert await closet.snapshot(ALICE) == before

    run(scenario)


def test_retake_as_print_sets_allow_print():
    async def scenario(closet):
        old = await closet.with_files(ALICE, reading="needs_retake")
        new = await closet.intake.retake(ALICE, old.id, is_print=True)
        first = await closet.store.garment(ALICE, new.id)
        await closet.set(ALICE, new.id, reading="failed")
        again = await closet.intake.retake(ALICE, new.id, is_print=False)
        second = await closet.store.garment(ALICE, again.id)
        return first.allow_print, second.allow_print

    assert run(scenario) == (True, True)


def test_a_retake_of_anothers_garment_answers_like_an_unknown_one():
    async def scenario(closet):
        theirs = await closet.with_files(BOB, reading="needs_retake")
        ready = await closet.with_files(BOB, reading="ready")
        before = await closet.snapshot(BOB)
        messages = {
            await refused(
                GarmentNotFound,
                closet.intake.retake(ALICE, garment_id, is_print=False),
            )
            for garment_id in (theirs.id, ready.id, ID)
        }
        assert await closet.snapshot(BOB) == before
        assert await closet.store.garments(ALICE) == ()
        return messages

    assert run(scenario) == {"no such garment"}


def test_a_retake_counts_towards_the_daily_limit():
    async def scenario(closet):
        old = await closet.with_files(ALICE, reading="needs_retake")
        new = await closet.intake.retake(ALICE, old.id, is_print=False)
        await closet.set(ALICE, new.id, reading="needs_retake")
        before = await closet.snapshot(ALICE)
        await refused(
            DailyLimitReached, closet.intake.retake(ALICE, new.id, is_print=False)
        )
        assert await closet.snapshot(ALICE) == before

    run(scenario, daily=2)


def test_a_retake_stands_when_the_old_files_cannot_be_deleted():
    async def scenario(closet):
        old = await closet.with_files(ALICE, reading="needs_retake")
        closet.files.delete_error = UpstreamError("Blob store failed")
        new = await closet.intake.retake(ALICE, old.id, is_print=False)
        assert [g.id for g in await closet.store.garments(ALICE)] == [new.id]
        return old.id, new.id

    with structlog.testing.capture_logs() as logs:
        old_id, new_id = run(scenario)
    assert [entry["event"] for entry in logs] == ["closet_old_files_kept"] * 2
    assert not any(secret in str(logs) for secret in (ALICE, old_id, new_id))


@pytest.mark.parametrize("failing", ["delete_photo", "delete_cutout"])
def test_a_retake_still_deletes_one_old_file_when_the_other_fails(failing):
    async def fail(user_key, garment_id):
        raise UpstreamError("Blob store failed")

    async def scenario(closet):
        old = await closet.with_files(ALICE, reading="needs_retake")
        setattr(closet.files, failing, fail)
        await closet.intake.retake(ALICE, old.id, is_print=False)
        _, stored = await closet.snapshot(ALICE)
        return old.id, set(stored)

    with structlog.testing.capture_logs() as logs:
        old_id, left = run(scenario)

    path = upload_path if failing == "delete_photo" else cutout_path
    assert left == {path(ALICE, old_id)}
    assert [(e["event"], e["error"]) for e in logs] == [
        ("closet_old_files_kept", "UpstreamError")
    ]
    assert not any(secret in str(logs) for secret in (ALICE, old_id))
