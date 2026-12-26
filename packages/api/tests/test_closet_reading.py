"""Reading one photo in the background: what it saves, keeps, retries and deletes."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

import pytest
import structlog
from coolhunter_api.application.closet_reading import (
    LEASE,
    MAX_ATTEMPTS,
    READ_DEADLINE,
    ReadGarment,
)
from coolhunter_api.application.ports import (
    ClosetSettings,
    NeedsRetake,
    cutout_path,
)
from coolhunter_api.domain.closet import Answer, Garment, Kind, Owner, correct
from coolhunter_api.platform.errors import GarmentNotFound, UpstreamError
from coolhunter_api.testing import (
    FAKE_CUT_GARMENT,
    FAKE_GARMENT_WORDS,
    FakeGarmentCutter,
    FakeGarmentReader,
    InMemoryClosetFiles,
    InMemoryClosetStore,
)

ALICE = "a" * 64
ONE = "11111111-1111-4111-8111-111111111111"
TWO = "22222222-2222-4222-8222-222222222222"
START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
PHOTO = b"fake-photo"


class Clock:
    def __init__(self) -> None:
        self.current = START

    def now(self) -> datetime:
        return self.current


class Store(InMemoryClosetStore):
    """Set a name in `broken` to make that method fail."""

    def __init__(self) -> None:
        super().__init__()
        self.broken: set[str] = set()

    def _check(self, name):
        if name in self.broken:
            raise UpstreamError("")

    async def claim(self, *args, **kwargs):
        self._check("claim")
        return await super().claim(*args, **kwargs)

    async def mutate(self, *args, **kwargs):
        self._check("mutate")
        return await super().mutate(*args, **kwargs)

    async def settings(self, *args):
        self._check("settings")
        return await super().settings(*args)

    async def release(self, *args):
        self._check("release")
        await super().release(*args)


class Files(InMemoryClosetFiles):
    def __init__(self) -> None:
        super().__init__()
        self.photo_error: Exception | None = None
        self.save_error: Exception | None = None
        self.after_save = None

    async def photo(self, user_key, garment_id):
        if self.photo_error:
            raise self.photo_error
        return await super().photo(user_key, garment_id)

    async def save_cutout(self, user_key, garment_id, picture):
        if self.save_error:
            raise self.save_error
        path = await super().save_cutout(user_key, garment_id, picture)
        if self.after_save:
            await self.after_save()
        return path


class Reader(FakeGarmentReader):
    """Runs `meanwhile` while the first picture is being read."""

    error: Exception | None = None
    meanwhile = None

    async def read(self, on_grey):
        meanwhile, self.meanwhile = self.meanwhile, None
        if meanwhile:
            await meanwhile()
        if self.error:
            raise self.error
        return await super().read(on_grey)


class Closet:
    def __init__(self, *, at_once=3):
        self.clock = Clock()
        self.store = Store()
        self.files = Files()
        self.cutter = FakeGarmentCutter()
        self.reader = Reader()
        self.read = ReadGarment(
            self.store,
            self.files,
            self.cutter,
            self.reader,
            self.clock,
            at_once=at_once,
        )

    async def queue(self, garment_id=ONE, *, photo=PHOTO, **fields):
        garment = Garment(id=garment_id, created_at=START, **fields)
        await self.store.reserve(ALICE, [garment], START.date(), daily=100, closet=100)
        await self.store.mark_queued(ALICE, [garment_id], START, timedelta(0))
        if photo:
            self.files.put_photo(ALICE, garment_id, photo)

    async def garment(self, garment_id=ONE):
        return await self.store.garment(ALICE, garment_id)

    async def consent(self, keep):
        await self.store.change_settings(
            ALICE, lambda s: ClosetSettings(keep_pictures=keep)
        )

    async def delete(self):
        """As the app deletes a garment: the row first, then its files."""
        await self.store.delete(ALICE, ONE)
        await self.files.delete_photo(ALICE, ONE)
        await self.files.delete_cutout(ALICE, ONE)

    async def forget(self):
        await self.store.forget(ALICE)
        await self.files.delete_all(ALICE)


def run(scenario, **options):
    return asyncio.run(scenario(Closet(**options)))


def test_limits():
    assert (MAX_ATTEMPTS, LEASE) == (4, timedelta(minutes=5))


def test_happy_path():
    async def scenario(closet):
        await closet.queue()
        assert await closet.read(ONE) == "done"
        garment = await closet.garment()
        assert garment.reading == "ready"
        assert garment.look.colors == FAKE_CUT_GARMENT.colors
        assert garment.kind == FAKE_GARMENT_WORDS.kind
        assert garment.look.pattern == "plain"
        assert garment.look.material == "cotton"
        assert garment.cutout == cutout_path(ALICE, ONE)
        assert closet.files.cutouts == {garment.cutout: FAKE_CUT_GARMENT.picture}
        assert closet.files.photos == {}
        assert closet.cutter.calls == [(PHOTO, False)]
        assert closet.reader.calls == [FAKE_CUT_GARMENT.on_grey]

    run(scenario)


def test_allow_print_reaches_the_cutter():
    async def scenario(closet):
        await closet.queue(allow_print=True)
        await closet.read(ONE)
        assert closet.cutter.calls == [(PHOTO, True)]

    run(scenario)


def test_at_once_reaches_the_claim():
    async def scenario(closet):
        await closet.queue(ONE)
        await closet.queue(TWO)
        second = []

        async def deliver():
            second.append(await closet.read(TWO))

        closet.reader.meanwhile = deliver
        assert await closet.read(ONE) == "done"
        assert second == ["retry"]
        assert (await closet.garment(TWO)).reading == "queued"
        # the finished reading gave up its place
        assert await closet.read(TWO) == "done"

    run(scenario, at_once=1)


def test_busy_is_retry_and_changes_nothing():
    async def scenario(closet):
        await closet.queue()
        await closet.store.claim(ONE, START, lease=LEASE, at_once=3)
        before = await closet.garment()
        assert await closet.read(ONE) == "retry"
        assert await closet.garment() == before
        assert closet.cutter.calls == []
        assert len(closet.files.photos) == 1
        # the other holder's claim stands
        assert await closet.read(ONE) == "retry"

    run(scenario)


def test_gone_is_done():
    async def scenario(closet):
        assert await closet.read(ONE) == "done"
        assert closet.cutter.calls == []

    run(scenario)


def test_second_delivery_does_nothing():
    async def scenario(closet):
        await closet.queue()
        await closet.read(ONE)
        before = await closet.garment(), dict(closet.files.cutouts)
        assert await closet.read(ONE) == "done"
        assert (await closet.garment(), closet.files.cutouts) == before
        assert len(closet.cutter.calls) == 1

    run(scenario)


def test_an_unreachable_store_is_retry():
    async def scenario(closet):
        await closet.queue()
        closet.store.broken = {"claim"}
        assert await closet.read(ONE) == "retry"
        assert len(closet.files.photos) == 1

    run(scenario)


@pytest.mark.parametrize("reason", ["person", "too_alike", "unreadable"])
def test_retake_deletes_the_photo(reason):
    async def scenario(closet):
        await closet.queue()
        closet.cutter._scripted[PHOTO] = NeedsRetake(reason)
        assert await closet.read(ONE) == "done"
        garment = await closet.garment()
        assert (garment.reading, garment.retake_reason) == ("needs_retake", reason)
        assert closet.files.photos == {}
        assert closet.files.cutouts == {}
        assert closet.reader.calls == []

    run(scenario)


def test_too_large_a_photo_is_a_retake():
    async def scenario(closet):
        closet.files._max_bytes = 3
        await closet.queue()
        assert await closet.read(ONE) == "done"
        garment = await closet.garment()
        assert (garment.reading, garment.retake_reason) == (
            "needs_retake",
            "unreadable",
        )
        assert closet.files.photos == {}

    run(scenario)


def test_missing_photo_is_failed():
    async def scenario(closet):
        await closet.queue(photo=None)
        assert await closet.read(ONE) == "done"
        assert (await closet.garment()).reading == "failed"

    run(scenario)


def break_fetch(closet):
    closet.files.photo_error = UpstreamError("")


def break_cut(closet):
    closet.cutter._scripted[PHOTO] = RuntimeError("the model did not load")


def break_save(closet):
    closet.files.save_error = UpstreamError("")


def break_settings(closet):
    closet.store.broken = {"settings"}


@pytest.mark.parametrize(
    "break_it", [break_fetch, break_cut, break_save, break_settings]
)
def test_temporary_failure_keeps_the_photo_and_releases_the_claim(break_it):
    async def scenario(closet):
        await closet.queue()
        break_it(closet)
        # "retry" each time and not "busy": the claim was released
        for attempt in range(1, MAX_ATTEMPTS):
            assert await closet.read(ONE) == "retry"
            assert (await closet.garment()).reading == "queued"
            assert len(closet.files.photos) == 1
            assert closet.files.cutouts == {}
        claim = await closet.store.claim(ONE, START, lease=LEASE, at_once=1)
        assert claim.attempt == MAX_ATTEMPTS

    run(scenario)


def test_model_failure_keeps_the_photo_until_the_fourth():
    async def scenario(closet):
        await closet.queue()
        closet.reader.error = UpstreamError("")
        for _ in range(1, MAX_ATTEMPTS):
            assert await closet.read(ONE) == "retry"
            assert (await closet.garment()).reading == "queued"
            assert len(closet.files.photos) == 1
            assert closet.files.cutouts == {}

    run(scenario)


@pytest.mark.parametrize("break_it", [break_fetch, break_cut, break_save])
def test_fourth_failure_of_storage_or_cutout_is_failed_and_deletes_the_photo(
    break_it,
):
    async def scenario(closet):
        await closet.queue()
        break_it(closet)
        outcomes = [await closet.read(ONE) for _ in range(MAX_ATTEMPTS)]
        assert outcomes == ["retry", "retry", "retry", "done"]
        assert (await closet.garment()).reading == "failed"
        assert closet.files.photos == {}
        assert closet.files.cutouts == {}

    run(scenario)


def test_fourth_failure_of_the_model_is_ready_with_colour_and_no_type():
    async def scenario(closet):
        await closet.queue()
        closet.reader.error = UpstreamError("")
        outcomes = [await closet.read(ONE) for _ in range(MAX_ATTEMPTS)]
        assert outcomes == ["retry", "retry", "retry", "done"]
        garment = await closet.garment()
        assert garment.reading == "ready"
        assert garment.look.colors == FAKE_CUT_GARMENT.colors
        assert garment.kind == Kind()
        assert garment.look.pattern is None
        assert garment.cutout == cutout_path(ALICE, ONE)
        assert closet.files.photos == {}

    run(scenario)


def test_fifth_claim_after_crashes_is_failed_without_reading():
    async def scenario(closet):
        await closet.queue()
        # four readings that died: one saved its cutout first
        for _ in range(MAX_ATTEMPTS):
            await closet.store.claim(ONE, closet.clock.now(), lease=LEASE, at_once=3)
            closet.clock.current += LEASE
        await closet.files.save_cutout(ALICE, ONE, b"left over")
        assert await closet.read(ONE) == "done"
        assert (await closet.garment()).reading == "failed"
        assert closet.cutter.calls == []
        assert closet.files.photos == {}
        assert closet.files.cutouts == {}

    run(scenario)


def test_a_store_that_cannot_record_the_failure_is_retry():
    async def scenario(closet):
        await closet.queue(photo=None)
        closet.store.broken = {"mutate"}
        assert await closet.read(ONE) == "retry"
        closet.store.broken = set()
        assert await closet.read(ONE) == "done"
        assert (await closet.garment()).reading == "failed"

    run(scenario)


def test_a_release_that_fails_does_not_undo_the_reading():
    async def scenario(closet):
        await closet.queue()
        closet.store.broken = {"release"}
        assert await closet.read(ONE) == "done"
        assert (await closet.garment()).reading == "ready"

    run(scenario)


def test_a_photo_that_cannot_be_deleted_is_left_for_the_sweep():
    async def scenario(closet):
        await closet.queue()
        closet.files.delete_error = UpstreamError("")
        assert await closet.read(ONE) == "done"
        assert (await closet.garment()).reading == "ready"
        assert len(closet.files.photos) == 1

    run(scenario)


def test_answers_given_while_reading_survive():
    async def scenario(closet):
        await closet.queue()
        owner = Owner(still_wears=Answer(value=True, asked_on=START.date()))

        async def answer():
            await closet.store.mutate(
                ALICE,
                {
                    ONE: lambda g: correct(
                        g.model_copy(update={"owner": owner}), type="hoodie"
                    )
                },
            )

        closet.reader.meanwhile = answer
        await closet.read(ONE)
        garment = await closet.garment()
        assert garment.owner == owner
        assert garment.kind.type == "hoodie"
        assert garment.reading == "ready"

    run(scenario)


def test_refused_consent_saves_no_cutout():
    async def scenario(closet):
        await closet.consent(False)
        await closet.queue()
        saved = []

        async def note():
            saved.append(True)

        closet.files.after_save = note
        assert await closet.read(ONE) == "done"
        assert saved == []
        garment = await closet.garment()
        assert (garment.reading, garment.cutout) == ("ready", None)
        assert closet.files.cutouts == {}

    run(scenario)


def test_consent_withdrawn_while_reading_leaves_no_cutout():
    async def scenario(closet):
        await closet.consent(True)
        await closet.queue()

        async def withdraw():
            # after the cutout is saved, so only the second check can see it
            await closet.consent(False)

        closet.files.after_save = withdraw
        assert await closet.read(ONE) == "done"
        garment = await closet.garment()
        assert (garment.reading, garment.cutout) == ("ready", None)
        assert closet.files.cutouts == {}

    run(scenario)


def test_a_second_consent_check_that_fails_leaves_the_reading_done():
    async def scenario(closet):
        await closet.queue()

        async def break_settings_after_saving():
            closet.store.broken = {"settings"}

        closet.files.after_save = break_settings_after_saving
        assert await closet.read(ONE) == "done"
        assert (await closet.garment()).reading == "ready"
        assert closet.files.photos == {}
        assert len(closet.files.cutouts) == 1

    run(scenario)


@pytest.mark.parametrize("gone", ["delete", "forget"])
@pytest.mark.parametrize("moment", ["reading", "saved"])
@pytest.mark.parametrize("break_it", [None, "model", "mutate"])
def test_deleted_or_forgotten_while_reading_leaves_no_file_and_no_row(
    gone, moment, break_it
):
    async def scenario(closet):
        await closet.queue()

        async def remove():
            await getattr(closet, gone)()
            if break_it == "mutate":
                closet.store.broken = {"mutate"}

        if break_it == "model":
            closet.reader.error = UpstreamError("")
        if moment == "reading":
            closet.reader.meanwhile = remove
        else:
            closet.files.after_save = remove
        outcome = await closet.read(ONE)
        if moment == "saved" and break_it == "model":
            return  # nothing is saved when the model fails before the last try
        closet.store.broken = set()
        if outcome == "retry":
            assert await closet.read(ONE) == "done"
        assert await closet.store.garments(ALICE) == ()
        assert closet.files.photos == {}
        assert closet.files.cutouts == {}

    run(scenario)


@pytest.mark.parametrize("late", ["success", "failure", "retake"])
def test_a_reading_that_outlived_its_lease_does_not_undo_the_newer_one(late):
    async def scenario(closet):
        await closet.queue()

        async def overtake():
            closet.clock.current += LEASE
            assert await closet.read(ONE) == "done"
            if late == "failure":
                closet.reader.error = UpstreamError("")
            if late == "retake":
                closet.reader.error = NeedsRetake("too_alike")

        closet.reader.meanwhile = overtake
        await closet.read(ONE)
        garment = await closet.garment()
        assert garment.reading == "ready"
        assert closet.files.cutouts == {garment.cutout: FAKE_CUT_GARMENT.picture}
        assert closet.files.photos == {}

    run(scenario)


SHORT = timedelta(milliseconds=50)


def test_the_read_deadline_is_well_under_the_lease():
    assert READ_DEADLINE == LEASE - timedelta(minutes=1)


async def hang():
    await asyncio.Event().wait()


async def hang_despite_cancellation():
    """A step that swallows the deadline and then returns its result."""
    try:
        await hang()
    except asyncio.CancelledError:
        pass


def slow_step(closet, step, pause):
    """Make one read step `pause` before it does its work."""
    target, name = {
        "fetch": (closet.files, "photo"),
        "cut": (closet.cutter, "cut"),
        "words": (closet.reader, "read"),
        "save": (closet.files, "save_cutout"),
    }[step]
    work = getattr(target, name)

    async def slow(*args, **kwargs):
        await pause()
        return await work(*args, **kwargs)

    setattr(target, name, slow)


def short_reader(closet):
    return ReadGarment(
        closet.store,
        closet.files,
        closet.cutter,
        closet.reader,
        closet.clock,
        at_once=3,
        deadline=SHORT,
    )


@pytest.mark.parametrize(
    "step, pause",
    [
        ("fetch", hang),
        ("cut", hang),
        ("words", hang),
        ("save", hang),
        ("fetch", hang_despite_cancellation),
        ("cut", hang_despite_cancellation),
        ("words", hang_despite_cancellation),
    ],
)
def test_a_reading_past_its_deadline_saves_and_deletes_nothing(step, pause):
    async def scenario(closet):
        await closet.queue()
        # left by a try that died: an overrun must not delete it either
        await closet.files.save_cutout(ALICE, ONE, b"left over")
        before = await closet.garment(), dict(closet.files.cutouts)
        slow_step(closet, step, pause)
        assert await short_reader(closet)(ONE) == "retry"
        assert (await closet.garment(), closet.files.cutouts) == before
        assert len(closet.files.photos) == 1

    run(scenario)


def test_the_fourth_overrun_is_left_for_the_next_claim_to_fail():
    async def scenario(closet):
        await closet.queue()
        slow_step(closet, "cut", hang)
        read = short_reader(closet)
        outcomes = [await read(ONE) for _ in range(MAX_ATTEMPTS)]
        assert outcomes == ["retry"] * MAX_ATTEMPTS
        assert (await closet.garment()).reading == "queued"
        assert await read(ONE) == "done"
        assert (await closet.garment()).reading == "failed"
        assert closet.files.photos == {}

    run(scenario)


def test_an_overrun_holder_keeps_the_cutout_a_newer_one_has_yet_to_record():
    async def scenario(closet):
        await closet.queue()
        saved, record = asyncio.Event(), asyncio.Event()
        newer = []

        async def saved_but_not_recorded():
            saved.set()
            await record.wait()

        async def overtaken():
            closet.clock.current += LEASE
            closet.files.after_save = saved_but_not_recorded
            newer.append(asyncio.create_task(closet.read(ONE)))
            await saved.wait()
            await hang()

        closet.reader.meanwhile = overtaken
        assert await short_reader(closet)(ONE) == "retry"
        assert list(closet.files.cutouts) == [cutout_path(ALICE, ONE)]
        assert (await closet.garment()).reading == "queued"
        record.set()
        assert await newer[0] == "done"
        garment = await closet.garment()
        assert garment.reading == "ready"
        assert closet.files.cutouts == {garment.cutout: FAKE_CUT_GARMENT.picture}

    run(scenario)


def test_nothing_about_the_garment_is_logged(caplog):
    secret = "secret navy t_shirt " + PHOTO.decode()

    async def scenario(closet):
        await closet.queue()
        closet.reader.error = UpstreamError(secret)
        await closet.read(ONE)
        closet.reader.error = None
        closet.files.save_error = RuntimeError(secret)
        await closet.read(ONE)
        closet.files.save_error = None
        closet.files.delete_error = RuntimeError(secret)
        closet.store.broken = {"release"}
        await closet.read(ONE)
        with pytest.raises(GarmentNotFound):
            await closet.store.garment(ALICE, TWO)

    with caplog.at_level(logging.DEBUG), structlog.testing.capture_logs() as logs:
        run(scenario)
    assert logs
    written = repr(logs) + caplog.text
    for word in ("secret", "navy", "t_shirt", "fake-", ALICE, ONE):
        assert word not in written
    assert all(set(entry) <= {"event", "log_level", "error"} for entry in logs)
