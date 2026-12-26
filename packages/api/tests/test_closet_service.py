"""The closet's use cases: what a person sees, answers, changes and removes."""

import asyncio
from datetime import UTC, date, datetime, timedelta

import pytest
import structlog
from coolhunter_api.application.closet import (
    Answers,
    Closet,
    GarmentChange,
)
from coolhunter_api.application.closet_reading import ReadGarment
from coolhunter_api.application.ports import ClosetSettings, cutout_path, upload_path
from coolhunter_api.domain.closet import (
    COLOURS,
    TYPES,
    Answer,
    Garment,
    GarmentColour,
    Kind,
    Look,
    Owner,
    lab_of,
)
from coolhunter_api.domain.closet_rules import ROLES
from coolhunter_api.domain.profile import ColourFact, Season
from coolhunter_api.platform.errors import (
    GarmentNotFound,
    InvalidGarmentChange,
    UpstreamError,
)
from coolhunter_api.testing import (
    FakeGarmentCutter,
    FakeGarmentReader,
    InMemoryClosetFiles,
    InMemoryClosetStore,
    InMemoryProfileStore,
)
from pydantic import ValidationError

ALICE = "a" * 64
BOB = "b" * 64
ONE = "11111111-1111-4111-8111-111111111111"
TWO = "22222222-2222-4222-8222-222222222222"
THREE = "33333333-3333-4333-8333-333333333333"
MISSING = "99999999-9999-4999-8999-999999999999"
START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
DAY = date(2026, 11, 1)


class Clock:
    def __init__(self) -> None:
        self.current = START

    def now(self) -> datetime:
        return self.current


class Store(InMemoryClosetStore):
    """Counts writes to garments; `before_delete` runs just before a row goes."""

    def __init__(self) -> None:
        super().__init__()
        self.writes = 0
        self.before_delete = None

    async def mutate(self, user_key, changes):
        self.writes += 1
        return await super().mutate(user_key, changes)

    async def delete(self, user_key, garment_id):
        hook, self.before_delete = self.before_delete, None
        if hook:
            await hook()
        await super().delete(user_key, garment_id)


class Files(InMemoryClosetFiles):
    """Set `failing` to the names of the methods that raise."""

    def __init__(self) -> None:
        super().__init__()
        self.failing: set[str] = set()

    def _check(self, name):
        if name in self.failing:
            raise UpstreamError("")

    async def delete_photo(self, user_key, garment_id):
        self._check("delete_photo")
        await super().delete_photo(user_key, garment_id)

    async def delete_cutout(self, user_key, garment_id):
        self._check("delete_cutout")
        await super().delete_cutout(user_key, garment_id)

    async def delete_cutouts(self, user_key):
        self._check("delete_cutouts")
        await super().delete_cutouts(user_key)


class World:
    def __init__(self) -> None:
        self.clock = Clock()
        self.store = Store()
        self.files = Files()
        self.profiles = InMemoryProfileStore()
        self.closet = Closet(self.store, self.files, self.profiles, self.clock)

    async def add(
        self,
        garment_id=ONE,
        user_key=ALICE,
        *,
        type="hoodie",
        color="pink",
        worn=True,
        fit="good",
        photo=False,
        cutout=True,
        checked=False,
        reading="ready",
        **fields,
    ):
        path = None
        if cutout:
            path = await self.files.save_cutout(user_key, garment_id, b"cutout")
        garment = Garment(
            id=garment_id,
            reading=reading,
            kind=Kind(family=TYPES[type].family, type=type),
            look=Look(
                colors=(
                    GarmentColour(name=color, lab=lab_of(COLOURS[color]), share=1.0),
                ),
                pattern="plain",
            ),
            owner=Owner(
                still_wears=None if worn is None else Answer(value=worn, asked_on=DAY),
                fit=None if fit is None else Answer(value=fit, asked_on=DAY),
                checked=checked,
            ),
            cutout=path,
            created_at=START,
            **fields,
        )
        await self.store.reserve(
            user_key, [garment], START.date(), daily=1000, closet=1000
        )
        if photo:
            self.files.put_photo(user_key, garment_id, b"photo")

    async def stored(self, garment_id=ONE, user_key=ALICE):
        return await self.store.garment(user_key, garment_id)

    def has_files(self, garment_id=ONE, user_key=ALICE):
        return (
            upload_path(user_key, garment_id) in self.files.photos,
            cutout_path(user_key, garment_id) in self.files.cutouts,
        )


def run(scenario):
    return asyncio.run(scenario(World()))


# --- what the person sees


def test_view_hides_reservations_and_blob_paths():
    async def scenario(world):
        await world.add(ONE)
        await world.add(TWO, reading="reserved", cutout=False)
        await world.add(THREE, BOB)
        return await world.closet.view(ALICE)

    view = run(scenario)
    assert [g.id for g in view.garments] == [ONE]
    assert view.garments[0].has_picture
    assert view.garments[0].judgement.verdict == "stay"
    assert view.keep_pictures is None
    text = view.model_dump_json()
    assert "closet/" not in text and ALICE not in text
    assert "schema_version" not in text and '"status"' not in text


def test_view_lists_every_role_and_the_gaps_of_the_shown_ones():
    async def scenario(world):
        await world.add(ONE)
        return await world.closet.view(ALICE)

    view = run(scenario)
    assert set(view.roles) == {role.id for role in ROLES}
    assert view.roles["white_shirt"] and not view.roles["dress_or_skirt"]
    assert [g.role for g in view.gaps] == [
        r for r, shown in view.roles.items() if shown
    ]


def test_a_queued_garment_fills_no_gap_and_adds_no_fit_complaint():
    async def scenario(world):
        await world.add(ONE, type="sneakers", color="white", reading="queued")
        await world.add(TWO, type="jeans", color="navy", fit="poor", reading="failed")
        return await world.closet.view(ALICE)

    gaps = {g.role: g.text for g in run(scenario).gaps}
    assert "clean_sneakers" in gaps
    assert gaps["dark_jeans"] == "You have no dark jeans."


def test_new_colour_study_changes_the_verdict_without_a_write():
    async def scenario(world):
        await world.add(ONE)
        before = await world.closet.view(ALICE)
        await world.profiles.mutate(
            ALICE,
            lambda p: p.set(
                ColourFact(season=Season.WARM_AUTUMN, confirmed_at=START), START
            ),
        )
        after = await world.closet.view(ALICE)
        return before, after, world.store.writes

    before, after, writes = run(scenario)
    assert before.garments[0].judgement.verdict == "stay"
    assert after.garments[0].judgement.verdict == "combine"
    assert writes == 0


def test_stuck_after_15_minutes():
    async def scenario(world):
        await world.add(ONE, reading="reserved", cutout=False)
        await world.add(TWO)
        await world.store.mark_queued(ALICE, [ONE], START, timedelta(0))
        seen = []
        for minutes in (15, 16):
            world.clock.current = START + timedelta(minutes=minutes)
            view = await world.closet.view(ALICE)
            seen.append({g.id: g.stuck for g in view.garments})
        return seen

    assert run(scenario) == [{ONE: False, TWO: False}, {ONE: True, TWO: False}]


def test_to_check_counts_what_was_read_and_not_looked_over():
    async def scenario(world):
        readings = ("ready", "needs_retake", "failed", "queued", "reserved")
        for n, reading in enumerate(readings, 1):
            await world.add(f"{n}{ONE[1:]}", reading=reading)
        await world.add(f"6{ONE[1:]}", checked=True)
        await world.add(f"7{ONE[1:]}", BOB)
        return await world.closet.to_check(ALICE)

    assert run(scenario) == 3


# --- answers


def test_answers_stamp_the_date():
    async def scenario(world):
        await world.add(ONE, worn=None, fit=None)
        await world.add(TWO, worn=None, fit=None)
        world.clock.current = datetime(2026, 12, 3, 23, 30, tzinfo=UTC)
        view = await world.closet.answer(
            ALICE,
            Answers(still_wears={ONE: False}, fit={ONE: "poor"}, checked={TWO}),
        )
        return view, await world.stored(ONE), await world.stored(TWO)

    view, one, two = run(scenario)
    today = date(2026, 12, 3)
    assert one.owner.still_wears == Answer(value=False, asked_on=today)
    assert one.owner.fit == Answer(value="poor", asked_on=today)
    assert not one.owner.checked
    assert two.owner == Owner(checked=True)
    assert {g.id: g.owner for g in view.garments} == {ONE: one.owner, TWO: two.owner}


@pytest.mark.parametrize("other", [TWO, MISSING])
@pytest.mark.parametrize("field", ["still_wears", "fit", "checked"])
def test_answers_with_a_foreign_id_change_nothing(other, field):
    values = {
        "still_wears": {ONE: False, other: False},
        "fit": {ONE: "poor", other: "poor"},
        "checked": {ONE, other},
    }

    async def scenario(world):
        await world.add(ONE)
        await world.add(TWO, BOB)
        before = await world.stored(ONE), await world.stored(TWO, BOB)
        with pytest.raises(GarmentNotFound):
            await world.closet.answer(ALICE, Answers(**{field: values[field]}))
        return before, (await world.stored(ONE), await world.stored(TWO, BOB))

    before, after = run(scenario)
    assert after == before


def test_no_answers_write_nothing():
    async def scenario(world):
        await world.closet.answer(ALICE, Answers())
        return world.store.writes

    assert run(scenario) == 0


# --- changes


def test_a_fix_is_kept_as_the_persons_own():
    async def scenario(world):
        await world.add(ONE)
        await world.closet.change(
            ALICE, ONE, GarmentChange(type="shirt", color="white", pattern="striped")
        )
        return await world.stored()

    garment = run(scenario)
    assert (garment.kind.type, garment.look.pattern) == ("shirt", "striped")
    assert [c.name for c in garment.look.colors] == ["white"]
    assert set(garment.corrected) == {"kind.type", "look.colors", "look.pattern"}


def test_keep_anyway_and_back():
    async def scenario(world):
        await world.add(ONE, fit="poor")
        seen = []
        for keep in (True, None, False):
            view = await world.closet.change(
                ALICE, ONE, GarmentChange(keep_anyway=keep)
            )
            garment = view.garments[0]
            seen.append((garment.owner.keep_anyway, garment.judgement.verdict))
        return seen, await world.stored()

    seen, stored = run(scenario)
    assert seen == [(True, "stay"), (True, "stay"), (False, "go")]
    assert stored.corrected == ()


def test_an_unknown_type_or_colour_changes_nothing():
    async def scenario(world):
        await world.add(ONE)
        before = await world.stored()
        for change in (GarmentChange(type="cape"), GarmentChange(color="mauve")):
            with pytest.raises(InvalidGarmentChange):
                await world.closet.change(ALICE, ONE, change)
        return before, await world.stored()

    before, after = run(scenario)
    assert after == before


@pytest.mark.parametrize(
    ("model", "values"),
    [
        (GarmentChange, {"keep_anyway": "yes"}),
        (GarmentChange, {"cutout": None}),
        (Answers, {"user_key": BOB}),
        (Answers, {"fit": {ONE: "tight"}}),
    ],
)
def test_loose_input_is_refused(model, values):
    with pytest.raises(ValidationError):
        model(**values)


# --- roles


def test_a_role_can_be_hidden_and_brought_back():
    async def scenario(world):
        await world.add(ONE)
        hidden = await world.closet.show_role(ALICE, "white_shirt", False)
        await world.closet.show_role(ALICE, "dress_or_skirt", True)
        back = await world.closet.show_role(ALICE, "white_shirt", True)
        return hidden, back

    hidden, back = run(scenario)
    assert not hidden.roles["white_shirt"]
    assert "white_shirt" not in [g.role for g in hidden.gaps]
    assert back.roles["white_shirt"] and back.roles["dress_or_skirt"]


def test_unknown_role_is_refused():
    async def scenario(world):
        with pytest.raises(InvalidGarmentChange):
            await world.closet.show_role(ALICE, "cape", False)
        return await world.store.settings(ALICE)

    assert run(scenario) == ClosetSettings()


# --- pictures and consent


def test_consent_stores_date_and_wording():
    async def scenario(world):
        await world.add(ONE)
        await world.closet.show_role(ALICE, "blazer", False)
        view = await world.closet.keep_pictures(ALICE, True, 3)
        return view, await world.store.settings(ALICE), world.has_files()

    view, settings, files = run(scenario)
    assert view.keep_pictures is True and view.garments[0].has_picture
    assert settings == ClosetSettings(
        keep_pictures=True,
        pictures_wording=3,
        pictures_answered_at=START,
        roles={"blazer": False},
    )
    assert files == (False, True)


def test_refusing_pictures_deletes_every_cutout_at_once():
    async def scenario(world):
        await world.add(ONE)
        # a cutout saved by a reading that has not recorded it yet
        await world.add(TWO, reading="queued", cutout=False)
        await world.files.save_cutout(ALICE, TWO, b"cutout")
        await world.add(THREE, BOB)
        view = await world.closet.keep_pictures(ALICE, False, 1)
        return view, await world.stored(), set(world.files.cutouts)

    view, one, cutouts = run(scenario)
    assert view.keep_pictures is False
    assert not any(g.has_picture for g in view.garments)
    assert one.cutout is None
    assert cutouts == {cutout_path(BOB, THREE)}


def test_the_refusal_is_stored_before_the_cutouts_are_looked_for():
    async def scenario(world):
        await world.add(ONE)
        world.files.failing = {"delete_cutouts"}
        with pytest.raises(UpstreamError):
            await world.closet.keep_pictures(ALICE, False, 1)
        settings = await world.store.settings(ALICE)
        view = await world.closet.view(ALICE)
        with pytest.raises(GarmentNotFound):
            await world.closet.picture(ALICE, ONE)
        world.files.failing = set()
        await world.closet.keep_pictures(ALICE, False, 1)
        return settings, view, world.has_files()

    settings, view, files = run(scenario)
    assert settings.keep_pictures is False
    assert not view.garments[0].has_picture
    assert files == (False, False)


def test_a_garment_removed_while_pictures_are_refused_is_passed_over():
    async def scenario(world):
        await world.add(ONE)
        await world.add(TWO)
        delete_cutouts = world.files.delete_cutouts
        listed = world.store.garments

        async def stale_list(user_key):
            garments = await listed(user_key)
            world.store.garments = listed
            await world.store.delete(ALICE, ONE)
            return garments

        async def then_stale(user_key):
            await delete_cutouts(user_key)
            world.store.garments = stale_list

        world.files.delete_cutouts = then_stale
        await world.closet.keep_pictures(ALICE, False, 1)
        return await world.stored(TWO)

    assert run(scenario).cutout is None


def test_picture_is_the_cutout_or_not_found():
    async def scenario(world):
        await world.add(ONE)
        await world.add(TWO, cutout=False)
        await world.add(THREE)
        await world.files.delete_cutout(ALICE, THREE)
        picture = await world.closet.picture(ALICE, ONE)
        for garment_id in (TWO, THREE):
            with pytest.raises(GarmentNotFound):
                await world.closet.picture(ALICE, garment_id)
        return picture

    assert run(scenario) == b"cutout"


# --- removing


def test_remove_deletes_photo_cutout_and_row():
    async def scenario(world):
        await world.add(ONE, photo=True)
        await world.add(TWO, photo=True)
        await world.closet.remove(ALICE, ONE)
        with pytest.raises(GarmentNotFound):
            await world.stored()
        return world.has_files(ONE), world.has_files(TWO)

    assert run(scenario) == ((False, False), (True, True))


def test_remove_deletes_a_cutout_the_row_does_not_name():
    async def scenario(world):
        await world.add(ONE, cutout=False)
        await world.files.save_cutout(ALICE, ONE, b"cutout")
        await world.closet.remove(ALICE, ONE)
        return world.has_files()

    assert run(scenario) == (False, False)


@pytest.mark.parametrize("failing", ["delete_photo", "delete_cutout"])
def test_file_failure_keeps_the_row(failing):
    async def scenario(world):
        await world.add(ONE, photo=True)
        world.files.failing = {failing}
        with pytest.raises(UpstreamError):
            await world.closet.remove(ALICE, ONE)
        return await world.stored()

    assert run(scenario).id == ONE


@pytest.mark.parametrize("failing", [set(), {"delete_photo"}, {"delete_cutout"}])
def test_files_that_arrive_while_removing_are_deleted_too(failing):
    # an upload link still works, and a reading may save, between the two passes
    async def scenario(world):
        await world.add(ONE, photo=True)

        async def arrive():
            world.files.put_photo(ALICE, ONE, b"late")
            await world.files.save_cutout(ALICE, ONE, b"late")
            world.files.failing = failing

        world.store.before_delete = arrive
        await world.closet.remove(ALICE, ONE)
        return world.has_files()

    # one delete that fails does not skip the other
    assert run(scenario) == ("delete_photo" in failing, "delete_cutout" in failing)


def test_a_cutout_saved_while_removing_is_deleted_too():
    async def scenario(world):
        await world.add(ONE, reading="queued", cutout=False, photo=True)
        fetched, go_on = asyncio.Event(), asyncio.Event()

        class Reader(FakeGarmentReader):
            async def read(self, on_grey):
                fetched.set()
                await go_on.wait()
                return await super().read(on_grey)

        read = ReadGarment(
            world.store,
            world.files,
            FakeGarmentCutter(),
            Reader(),
            world.clock,
            at_once=1,
        )
        reading = asyncio.create_task(read(ONE))
        await fetched.wait()
        saved = []

        async def finish_the_reading():
            go_on.set()
            assert await reading == "done"
            saved.append(world.has_files()[1])

        world.store.before_delete = finish_the_reading
        await world.closet.remove(ALICE, ONE)
        return saved, world.has_files(), await world.store.garments(ALICE)

    saved, files, garments = run(scenario)
    assert saved == [True]  # the race did happen
    assert files == (False, False)
    assert garments == ()


def test_a_failure_after_the_row_is_gone_is_logged_without_details():
    async def scenario(world):
        await world.add(ONE, photo=True)

        async def break_files():
            world.files.failing = {"delete_cutout"}

        world.store.before_delete = break_files
        await world.closet.remove(ALICE, ONE)
        return await world.store.garments(ALICE)

    with structlog.testing.capture_logs() as logs:
        assert run(scenario) == ()
    assert logs == [
        {
            "event": "closet_removed_files_kept",
            "error": "UpstreamError",
            "log_level": "warning",
        }
    ]


@pytest.mark.parametrize("garment_id", [TWO, MISSING, "not-an-id"])
def test_foreign_ids_answer_not_found(garment_id):
    async def scenario(world):
        await world.add(ONE)
        await world.add(TWO, BOB, photo=True)
        before = await world.stored(TWO, BOB)
        refusals = []
        for call in (
            world.closet.change(ALICE, garment_id, GarmentChange(keep_anyway=True)),
            world.closet.remove(ALICE, garment_id),
            world.closet.picture(ALICE, garment_id),
        ):
            with pytest.raises(GarmentNotFound) as refusal:
                await call
            refusals.append(str(refusal.value))
        assert await world.stored(TWO, BOB) == before
        return refusals, world.has_files(TWO, BOB)

    refusals, files = run(scenario)
    assert refusals == ["no such garment"] * 3
    assert files == (True, True)
