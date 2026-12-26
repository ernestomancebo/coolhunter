"""Reading one queued photo: claim, cut, name, save, then delete the original.

A delivery may repeat, die half way, or outlive its lease, and the person may
delete the garment or "forget me" meanwhile. So a result is written only to a
garment still queued, and a cutout stays only if its row points at it.

The cutout's path is the same for every holder, so fetching, cutting, naming and
saving must end before the lease does: past READ_DEADLINE a reading saves and
deletes nothing. When the outcome of the 4th try cannot be recorded, or that try
overruns, the garment stays queued and the next claim marks it failed.

Nothing about a garment, its pictures or an answer is logged: only static event
names and the type of an error, never its message or traceback.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Literal

import structlog

from coolhunter_api.application.ports import (
    Claim,
    Clock,
    ClosetFiles,
    ClosetStore,
    CutGarment,
    GarmentCutter,
    GarmentReader,
    GarmentWords,
    NeedsRetake,
)
from coolhunter_api.domain.closet import (
    Garment,
    Kind,
    Look,
    RetakeReason,
    apply_reading,
)
from coolhunter_api.platform.errors import (
    GarmentNotFound,
    PhotoMissing,
    PhotoTooLarge,
)

MAX_ATTEMPTS = 4
LEASE = timedelta(minutes=5)
READ_DEADLINE = LEASE - timedelta(minutes=1)
# what is saved when the model still fails on the last try: the colour alone
_UNNAMED = GarmentWords(kind=Kind(), pattern=None, details=(), material=None)

Outcome = Literal["done", "retry"]
Change = Callable[[Garment], Garment]

logger = structlog.get_logger()


class _Overrun(Exception):
    """The read steps passed their deadline."""


def _failed(garment: Garment) -> Garment:
    return garment.model_copy(update={"reading": "failed"})


def _needs_retake(reason: RetakeReason) -> Change:
    return lambda garment: garment.model_copy(
        update={"reading": "needs_retake", "retake_reason": reason}
    )


def _without_cutout(garment: Garment) -> Garment:
    return garment.model_copy(update={"cutout": None})


def _log(event: str, error: Exception) -> None:
    logger.warning(event, error=type(error).__name__)


class ReadGarment:
    def __init__(
        self,
        store: ClosetStore,
        files: ClosetFiles,
        cutter: GarmentCutter,
        reader: GarmentReader,
        clock: Clock,
        *,
        at_once: int,
        deadline: timedelta = READ_DEADLINE,
    ) -> None:
        self._store = store
        self._files = files
        self._cutter = cutter
        self._reader = reader
        self._clock = clock
        self._at_once = at_once
        self._deadline = deadline

    async def __call__(self, garment_id: str) -> Outcome:
        """ "retry" asks for the message to be delivered again. Never raises for
        a failure of the reading."""
        try:
            claim = await self._store.claim(
                garment_id, self._clock.now(), lease=LEASE, at_once=self._at_once
            )
        except Exception as error:  # noqa: BLE001 - the message is delivered again
            _log("closet_claim_failed", error)
            return "retry"
        if claim == "gone":
            return "done"
        if claim == "busy":
            return "retry"
        try:
            return await self._finish(claim)
        finally:
            # a finished reading still counts towards at_once until released
            await self._best_effort(
                "closet_release_failed", self._store.release(garment_id)
            )

    async def _finish(self, claim: Claim) -> Outcome:
        """Leave the garment read, refused or failed, or still queued for a retry."""
        user_key, garment_id = claim.user_key, claim.garment.id
        try:
            try:
                if claim.attempt > MAX_ATTEMPTS:  # every earlier try died
                    garment = await self._write(claim, _failed)
                else:
                    garment = await self._read(claim)
            except NeedsRetake as refusal:
                garment = await self._write(claim, _needs_retake(refusal.reason))
            except PhotoTooLarge:
                garment = await self._write(claim, _needs_retake("unreadable"))
            except PhotoMissing:
                garment = await self._write(claim, _failed)
            except GarmentNotFound:
                raise
            except _Overrun as error:
                # another holder may have the lease by now: touch nothing
                _log("closet_reading_overran", error)
                return "retry"
            except Exception as error:  # noqa: BLE001 - counted, then given up on
                _log("closet_reading_failed", error)
                if claim.attempt < MAX_ATTEMPTS:
                    await self._drop_unused_cutout(user_key, garment_id)
                    return "retry"
                garment = await self._write(claim, _failed)
        except GarmentNotFound:  # deleted or forgotten while being read
            await self._delete_cutout(user_key, garment_id)
            await self._delete_photo(user_key, garment_id)
            return "done"
        except Exception as error:  # noqa: BLE001 - the outcome was not recorded
            _log("closet_reading_failed", error)
            await self._drop_unused_cutout(user_key, garment_id)
            return "retry"
        if garment.cutout is None:
            # none was wanted, or a try that died left one behind
            await self._delete_cutout(user_key, garment_id)
        await self._delete_photo(user_key, garment_id)
        return "done"

    async def _read(self, claim: Claim) -> Garment:
        cut, words, cutout = await self._take_in(claim)
        look = Look(
            colors=cut.colors,
            pattern=words.pattern,
            details=words.details,
            material=words.material,
        )
        garment = await self._write(
            claim, lambda stored: apply_reading(stored, words.kind, look, cutout)
        )
        if garment.cutout is not None:
            garment = await self._withdraw_if_refused(claim, garment)
        return garment

    async def _take_in(
        self, claim: Claim
    ) -> tuple[CutGarment, GarmentWords, str | None]:
        """Fetch, cut, name and save the cutout, all within the deadline. A cut
        that is cancelled runs on in its thread, and its result is dropped."""
        user_key, garment_id = claim.user_key, claim.garment.id
        try:
            async with asyncio.timeout(self._deadline.total_seconds()) as limit:
                photo = await self._files.photo(user_key, garment_id)
                cut = await self._cutter.cut(
                    photo, allow_print=claim.garment.allow_print
                )
                try:
                    words = await self._reader.read(cut.on_grey)
                except Exception as error:
                    if claim.attempt < MAX_ATTEMPTS:
                        raise
                    _log("closet_garment_unnamed", error)
                    words = _UNNAMED
                refused = await self._refused(user_key)
                # a step may swallow the cancellation and return all the same
                if limit.expired():
                    raise _Overrun
                cutout = None
                if not refused:
                    cutout = await self._files.save_cutout(
                        user_key, garment_id, cut.picture
                    )
        except Exception:
            if limit.expired():
                raise _Overrun from None
            raise
        if limit.expired():
            raise _Overrun
        return cut, words, cutout

    async def _write(self, claim: Claim, change: Change) -> Garment:
        """Apply `change` to the garment as stored, unless another delivery has
        settled it already. Raises GarmentNotFound."""
        (garment,) = await self._store.mutate(
            claim.user_key,
            {
                claim.garment.id: lambda stored: (
                    change(stored) if stored.reading == "queued" else stored
                )
            },
        )
        return garment

    async def _refused(self, user_key: str) -> bool:
        """An unanswered question is not a refusal: the sweep settles those."""
        return (await self._store.settings(user_key)).keep_pictures is False

    async def _withdraw_if_refused(self, claim: Claim, garment: Garment) -> Garment:
        """Ask again, for a "no" given while the cutout was being saved. The
        reading is already recorded, so a failure here leaves it to the sweep."""
        try:
            if await self._refused(claim.user_key):
                (garment,) = await self._store.mutate(
                    claim.user_key, {garment.id: _without_cutout}
                )
        except GarmentNotFound:
            raise
        except Exception as error:  # noqa: BLE001 - see above
            _log("closet_consent_recheck_failed", error)
        return garment

    async def _drop_unused_cutout(self, user_key: str, garment_id: str) -> None:
        """Delete a cutout no row points at, so a garment deleted before the next
        delivery leaves nothing behind."""
        try:
            garment = await self._store.garment(user_key, garment_id)
            used = garment.cutout is not None
        except Exception:  # noqa: BLE001 - gone or unknown: a retry saves it again
            used = False
        if used:
            return
        await self._delete_cutout(user_key, garment_id)

    async def _delete_cutout(self, user_key: str, garment_id: str) -> None:
        await self._best_effort(
            "closet_cutout_kept", self._files.delete_cutout(user_key, garment_id)
        )

    async def _delete_photo(self, user_key: str, garment_id: str) -> None:
        # the sweep removes an original that could not be deleted here
        await self._best_effort(
            "closet_photo_kept", self._files.delete_photo(user_key, garment_id)
        )

    async def _best_effort(self, event: str, step: Awaitable[None]) -> None:
        try:
            await step
        except Exception as error:  # noqa: BLE001 - logged; the outcome stands
            _log(event, error)
