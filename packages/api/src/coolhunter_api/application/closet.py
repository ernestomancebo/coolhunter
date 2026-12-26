"""What a person does with their closet: look, answer, fix, remove and decide about
pictures.

Every call is scoped to one person, whose garment ids the store looks up among their
own, so someone else's garment answers exactly as one that does not exist. Verdicts
and gaps are worked out on each read, never stored. Nothing about a garment, its
pictures or an answer is logged: only static event names and the type of an error.

ClosetSweep is the daily exception: it works through everyone's leftovers, matching
each file to a garment by owner and id together.

A photo may be being read meanwhile (closet_reading), and a reading saves its cutout
before it records it. So removing and refusing pictures delete cutouts whether or not
a row names one.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Mapping
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import Literal

import structlog
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool

from coolhunter_api.application.closet_intake import CLOSET_SIZE, STUCK_AFTER
from coolhunter_api.application.ports import (
    Clock,
    ClosetFiles,
    ClosetSettings,
    ClosetStore,
    ProfileStore,
)
from coolhunter_api.domain.closet import (
    Answer,
    Garment,
    Kind,
    Look,
    Owner,
    Pattern,
    Reading,
    RetakeReason,
    correct,
)
from coolhunter_api.domain.closet_rules import (
    ROLES,
    Gap,
    Judgement,
    find_gaps,
    judge,
    shown_roles,
    taste_of,
)
from coolhunter_api.platform.errors import (
    GarmentNotFound,
    InvalidGarmentChange,
    PhotoMissing,
    UpstreamError,
)

# a garment whose photo has been dealt with, one way or another
_TO_CHECK = ("ready", "needs_retake", "failed")
# how long the sweep leaves a photo waiting to be read, or a cutout without consent
LEFTOVER_MAX_AGE = timedelta(days=1)
_ROLE_IDS = frozenset(role.id for role in ROLES)
# unknown keys are refused: nothing a request sends is silently dropped
_INPUT = ConfigDict(frozen=True, extra="forbid")

logger = structlog.get_logger()


class GarmentView(BaseModel):
    """A garment as its owner sees it: no path, only whether there is a picture."""

    model_config = ConfigDict(frozen=True)

    id: str
    reading: Reading
    retake_reason: RetakeReason | None
    stuck: bool
    kind: Kind
    look: Look
    owner: Owner
    has_picture: bool
    judgement: Judgement | None
    created_at: AwareDatetime


class ClosetView(BaseModel):
    """`roles` says of every role whether it is looked for."""

    model_config = ConfigDict(frozen=True)

    garments: tuple[GarmentView, ...]
    gaps: tuple[Gap, ...]
    roles: Mapping[str, bool]
    keep_pictures: bool | None


class ClosetStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    enabled: bool
    to_check: int = 0


class Answers(BaseModel):
    """What the person said, by garment id."""

    model_config = _INPUT

    # no closet holds more, so no answer names more
    still_wears: Mapping[str, StrictBool] = Field({}, max_length=CLOSET_SIZE)
    fit: Mapping[str, Literal["good", "poor"]] = Field({}, max_length=CLOSET_SIZE)
    checked: frozenset[str] = Field(frozenset(), max_length=CLOSET_SIZE)


class GarmentChange(BaseModel):
    """A field left None is not changed."""

    model_config = _INPUT

    type: str | None = None
    color: str | None = None
    pattern: Pattern | None = None
    keep_anyway: StrictBool | None = None


def _without_cutout(garment: Garment) -> Garment:
    return garment.model_copy(update={"cutout": None})


class Closet:
    def __init__(
        self,
        store: ClosetStore,
        files: ClosetFiles,
        profiles: ProfileStore,
        clock: Clock,
    ) -> None:
        self._store = store
        self._files = files
        self._profiles = profiles
        self._clock = clock

    async def _owned(self, user_key: str) -> list[Garment]:
        """What the person has, leaving out reservations still waiting for a photo."""
        return [
            garment
            for garment in await self._store.garments(user_key)
            if garment.status == "owned" and garment.reading != "reserved"
        ]

    async def view(self, user_key: str) -> ClosetView:
        owned = await self._owned(user_key)
        settings = await self._store.settings(user_key)
        taste = taste_of(await self._profiles.load(user_key))
        stuck = await self._store.stuck(user_key, self._clock.now() - STUCK_AFTER)
        ready = [garment for garment in owned if garment.reading == "ready"]
        shown = shown_roles(taste, settings.roles)
        return ClosetView(
            garments=tuple(
                GarmentView(
                    id=garment.id,
                    reading=garment.reading,
                    retake_reason=garment.retake_reason,
                    stuck=garment.id in stuck,
                    kind=garment.kind,
                    look=garment.look,
                    owner=garment.owner,
                    has_picture=garment.cutout is not None
                    and settings.keep_pictures is not False,
                    judgement=judge(garment, owned, taste),
                    created_at=garment.created_at,
                )
                for garment in owned
            ),
            gaps=find_gaps(ready, taste, settings.roles),
            roles={role.id: role.id in shown for role in ROLES},
            keep_pictures=settings.keep_pictures,
        )

    async def to_check(self, user_key: str) -> int:
        return sum(
            garment.reading in _TO_CHECK and not garment.owner.checked
            for garment in await self._owned(user_key)
        )

    async def answer(self, user_key: str, answers: Answers) -> ClosetView:
        """Save every answer or none. Raises GarmentNotFound."""
        today = self._clock.now().astimezone(UTC).date()

        def answered(garment_id: str) -> Callable[[Garment], Garment]:
            said: dict[str, object] = {}
            if garment_id in answers.still_wears:
                value = answers.still_wears[garment_id]
                said["still_wears"] = Answer(value=value, asked_on=today)
            if garment_id in answers.fit:
                said["fit"] = Answer(value=answers.fit[garment_id], asked_on=today)
            if garment_id in answers.checked:
                said["checked"] = True
            return lambda garment: garment.model_copy(
                update={"owner": garment.owner.model_copy(update=said)}
            )

        ids = {*answers.still_wears, *answers.fit, *answers.checked}
        if ids:
            await self._store.mutate(user_key, {i: answered(i) for i in ids})
        return await self.view(user_key)

    async def change(
        self, user_key: str, garment_id: str, change: GarmentChange
    ) -> ClosetView:
        """Raises GarmentNotFound, InvalidGarmentChange."""

        def changed(garment: Garment) -> Garment:
            garment = correct(
                garment, type=change.type, color=change.color, pattern=change.pattern
            )
            if change.keep_anyway is None:
                return garment
            owner = garment.owner.model_copy(update={"keep_anyway": change.keep_anyway})
            return garment.model_copy(update={"owner": owner})

        await self._store.mutate(user_key, {garment_id: changed})
        return await self.view(user_key)

    async def remove(self, user_key: str, garment_id: str) -> None:
        """Files first, so a failure to delete them keeps the row and can be tried
        again. Raises GarmentNotFound, UpstreamError."""
        # refused here, no file is touched for an id that is not this person's
        await self._store.garment(user_key, garment_id)
        await self._files.delete_photo(user_key, garment_id)
        await self._files.delete_cutout(user_key, garment_id)
        await self._store.delete(user_key, garment_id)
        # before the row went, an upload link still worked and a reading under
        # way could save a cutout
        for delete in (self._files.delete_photo, self._files.delete_cutout):
            try:
                await delete(user_key, garment_id)
            except UpstreamError as error:
                # the garment is gone, so there is nothing left to try again
                logger.warning("closet_removed_files_kept", error=type(error).__name__)

    async def picture(self, user_key: str, garment_id: str) -> bytes:
        """Raises GarmentNotFound when there is no picture to show."""
        garment = await self._store.garment(user_key, garment_id)
        settings = await self._store.settings(user_key)
        if garment.cutout is None or settings.keep_pictures is False:
            raise GarmentNotFound("no such garment")
        try:
            return await self._files.cutout(user_key, garment_id)
        except PhotoMissing:
            raise GarmentNotFound("no such garment") from None

    async def keep_pictures(
        self, user_key: str, keep: bool, wording: int
    ) -> ClosetView:
        """Record the answer to the pictures question; a "no" deletes them all."""
        now: datetime = self._clock.now()

        def answered(settings: ClosetSettings) -> ClosetSettings:
            return settings.model_copy(
                update={
                    "keep_pictures": keep,
                    "pictures_wording": wording,
                    "pictures_answered_at": now,
                }
            )

        # stored first: a reading that saves a cutout from here on sees the "no"
        await self._store.change_settings(user_key, answered)
        if not keep:
            await self._delete_pictures(user_key)
        return await self.view(user_key)

    async def _delete_pictures(self, user_key: str) -> None:
        # the whole folder: a cutout being saved has no row that names it yet
        await self._files.delete_cutouts(user_key)
        for garment in await self._store.garments(user_key):
            if garment.cutout is not None:
                with suppress(GarmentNotFound):  # removed meanwhile
                    await self._store.mutate(user_key, {garment.id: _without_cutout})

    async def show_role(self, user_key: str, role: str, shown: bool) -> ClosetView:
        """Raises InvalidGarmentChange."""
        if role not in _ROLE_IDS:
            raise InvalidGarmentChange("unknown role")
        await self._store.change_settings(
            user_key,
            lambda settings: settings.model_copy(
                update={"roles": {**settings.roles, role: shown}}
            ),
        )
        return await self.view(user_key)


def _by_owner(files: Iterable[tuple[str, str]]) -> dict[str, list[str]]:
    owners: dict[str, list[str]] = {}
    for user_key, garment_id in sorted(files):
        owners.setdefault(user_key, []).append(garment_id)
    return owners


async def _attempt[T](
    event: str, step: Awaitable[T], otherwise: T | None = None
) -> T | None:
    """The step's result, or `otherwise` when it failed, which is logged."""
    try:
        return await step
    except GarmentNotFound:  # removed meanwhile, which is what was wanted
        return otherwise
    except Exception as error:  # noqa: BLE001 - the next run tries again
        logger.warning(event, error=type(error).__name__)
        return otherwise


class ClosetSweep:
    """The closet's part of the daily purge.

    A photo goes once it is a day old, by its upload or by its garment, and at once
    when no garment is waiting for it. A cutout goes once it is a day old, unless
    its owner consented and still has the garment. Younger ones are left, since a
    reading may be writing them.

    No failure stops the rest, and whatever is left is found again by the next run.
    """

    def __init__(
        self,
        store: ClosetStore,
        files: ClosetFiles,
        *,
        max_age: timedelta = LEFTOVER_MAX_AGE,
    ) -> None:
        self._store = store
        self._files = files
        self._max_age = max_age

    async def __call__(self, now: datetime) -> int:
        """Return how many files were deleted."""
        cutoff = now - self._max_age
        await self._settle_stale(cutoff)
        deleted = await self._sweep_uploads(now, cutoff)
        deleted += await _attempt(
            "closet_sweep_strays_failed", self._files.delete_stray_uploads(cutoff), 0
        )
        deleted += await self._sweep_cutouts(cutoff)
        await _attempt(
            "closet_sweep_settings_failed",
            self._store.purge_settings(now.astimezone(UTC).date()),
        )
        return deleted

    async def _settle_stale(self, cutoff: datetime) -> None:
        stale = await _attempt(
            "closet_sweep_stale_failed", self._store.stale(cutoff), ()
        )
        for user_key, garment in stale:
            await self._settle(user_key, garment)

    async def _settle(self, user_key: str, garment: Garment) -> None:
        """A garment whose photo will not be read: a reservation is removed, and a
        queued one is marked failed."""
        if garment.reading == "reserved":
            step = self._store.delete(user_key, garment.id)
        else:
            step = self._store.mutate(
                user_key,
                {
                    garment.id: lambda stored: (
                        stored.model_copy(update={"reading": "failed"})
                        if stored.reading == "queued"
                        else stored
                    )
                },
            )
        await _attempt("closet_sweep_row_failed", step)

    async def _rows(self, user_key: str) -> dict[str, Garment] | None:
        """The person's garments by id, or None when they cannot be read."""
        garments = await _attempt(
            "closet_sweep_rows_failed", self._store.garments(user_key)
        )
        return None if garments is None else {g.id: g for g in garments}

    async def _sweep_uploads(self, now: datetime, cutoff: datetime) -> int:
        # listed before the rows are read: a row is made before its upload, so a
        # file without one here has no garment
        every = await _attempt(
            "closet_sweep_uploads_failed", self._files.uploads_before(now), ()
        )
        old = set(
            await _attempt(
                "closet_sweep_uploads_failed", self._files.uploads_before(cutoff), ()
            )
        )
        deleted = 0
        for user_key, ids in _by_owner({*every, *old}).items():
            rows = await self._rows(user_key)
            for garment_id in ids:
                garment = None if rows is None else rows.get(garment_id)
                waiting = garment is not None and garment.reading in (
                    "reserved",
                    "queued",
                )
                expired = (user_key, garment_id) in old or (
                    garment is not None and garment.created_at < cutoff
                )
                # unreadable rows keep a young photo, never an old one
                unwanted = rows is not None and not waiting
                if not (expired or unwanted):
                    continue
                if waiting:
                    await self._settle(user_key, garment)
                deleted += await self._delete(
                    self._files.delete_photo(user_key, garment_id)
                )
        return deleted

    async def _sweep_cutouts(self, cutoff: datetime) -> int:
        found = await _attempt(
            "closet_sweep_cutouts_failed", self._files.cutouts_before(cutoff), ()
        )
        deleted = 0
        for user_key, ids in _by_owner(found).items():
            settings = await _attempt(
                "closet_sweep_consent_failed", self._store.settings(user_key)
            )
            # an unknown answer may be a yes, and a deleted picture is gone
            if settings is None:
                continue
            consented = settings.keep_pictures is True
            rows = await self._rows(user_key)
            for garment_id in ids:
                if consented and (rows is None or garment_id in rows):
                    continue
                garment = None if rows is None else rows.get(garment_id)
                if rows is None or garment is not None and garment.cutout is not None:
                    await _attempt(
                        "closet_sweep_row_failed",
                        self._store.mutate(user_key, {garment_id: _without_cutout}),
                    )
                deleted += await self._delete(
                    self._files.delete_cutout(user_key, garment_id)
                )
        return deleted

    async def _delete(self, step: Awaitable[None]) -> int:
        async def counted() -> int:
            await step
            return 1

        return await _attempt("closet_sweep_file_kept", counted(), 0)
