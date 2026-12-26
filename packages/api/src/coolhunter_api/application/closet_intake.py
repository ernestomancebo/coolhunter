"""Taking photos into the closet: who may upload where.

The server makes every garment id and path. A link is signed only for a path
this person reserved and that has no photo yet, and every later step
carries garment ids, which the store looks up among this person's own. Someone
else's garment answers exactly as one that does not exist.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import structlog
from pydantic import BaseModel, ConfigDict

from coolhunter_api.application.ports import (
    Clock,
    ClosetFiles,
    ClosetStore,
    parse_upload_path,
    upload_path,
)
from coolhunter_api.domain.closet import Garment, Kind, Look
from coolhunter_api.platform.errors import (
    DomainRuleViolation,
    GarmentNotFound,
    InvalidGarmentChange,
    UpstreamError,
)

AT_A_TIME = 40
DAILY_PHOTOS = 100
CLOSET_SIZE = 200
# after this long a queued garment may be sent a second message
STUCK_AFTER = timedelta(minutes=15)
_RETAKABLE = ("needs_retake", "failed")

logger = structlog.get_logger()


class Reservation(BaseModel):
    """A garment waiting for its photo, and the one path the photo may go to."""

    model_config = ConfigDict(frozen=True)

    id: str
    upload_path: str


def _retaken(old: Garment, new: Garment, *, is_print: bool) -> Garment:
    """The new garment with what the person said about the old one. What only the
    old photo said is left behind."""
    if old.reading not in _RETAKABLE:
        raise InvalidGarmentChange("this garment does not need a new photo")
    look: dict[str, object] = {}
    if "look.colors" in old.corrected:
        look["colors"] = old.look.colors
    if "look.pattern" in old.corrected:
        look["pattern"] = old.look.pattern
    return new.model_copy(
        update={
            "status": old.status,
            "allow_print": old.allow_print or is_print,
            "kind": old.kind if "kind.type" in old.corrected else Kind(),
            "look": Look(**look),
            # the new photo's reading has yet to be looked over
            "owner": old.owner.model_copy(update={"checked": False}),
            "corrected": old.corrected,
        }
    )


class ClosetIntake:
    def __init__(
        self,
        store: ClosetStore,
        files: ClosetFiles,
        clock: Clock,
        *,
        daily: int = DAILY_PHOTOS,
        closet: int = CLOSET_SIZE,
        new_id: Callable[[], object] = uuid4,
    ) -> None:
        self._store = store
        self._files = files
        self._clock = clock
        self._daily = daily
        self._closet = closet
        self._new_id = new_id

    def _blank(self, now: datetime) -> Garment:
        return Garment(id=str(self._new_id()), created_at=now)

    async def reserve(self, user_key: str, count: int) -> tuple[Reservation, ...]:
        """Raises DomainRuleViolation, DailyLimitReached, ClosetFull."""
        if not 1 <= count <= AT_A_TIME:
            raise DomainRuleViolation(f"send between 1 and {AT_A_TIME} photos at once")
        now = self._clock.now()
        garments = [self._blank(now) for _ in range(count)]
        reservations = tuple(
            Reservation(id=g.id, upload_path=upload_path(user_key, g.id))
            for g in garments
        )
        await self._store.reserve(
            user_key,
            garments,
            now.astimezone(UTC).date(),
            daily=self._daily,
            closet=self._closet,
        )
        return reservations

    async def may_upload(self, user_key: str, pathname: str) -> None:
        """Return only if a link may be signed for pathname: this person reserved
        it and no photo is there yet. Raises GarmentNotFound, UpstreamError."""
        garment_id = parse_upload_path(pathname, user_key)
        if garment_id is None:
            raise GarmentNotFound("no such garment")
        garment = await self._store.garment(user_key, garment_id)
        if garment.reading != "reserved" or await self._files.has_photo(
            user_key, garment_id
        ):
            raise GarmentNotFound("no such garment")

    async def queue(self, user_key: str, ids: Sequence[str]) -> tuple[str, ...]:
        """Mark the uploaded garments queued and return the ids that need a
        message. Raises GarmentNotFound, queuing nothing."""
        return await self._store.mark_queued(
            user_key, ids, self._clock.now(), STUCK_AFTER
        )

    async def retake(
        self, user_key: str, garment_id: str, *, is_print: bool
    ) -> Reservation:
        """Swap the garment for a new reservation that keeps the person's answers.

        A new id, so a cached copy of the old picture is never served for it.
        Raises GarmentNotFound, InvalidGarmentChange, DailyLimitReached.
        """
        now = self._clock.now()
        new = self._blank(now)
        reservation = Reservation(id=new.id, upload_path=upload_path(user_key, new.id))
        await self._store.reserve(
            user_key,
            [new],
            now.astimezone(UTC).date(),
            daily=self._daily,
            closet=self._closet,
            replaces=garment_id,
            carry=lambda old, fresh: _retaken(old, fresh, is_print=is_print),
        )
        # the store has just found this id among the person's own garments
        for delete in (self._files.delete_photo, self._files.delete_cutout):
            try:
                await delete(user_key, garment_id)
            except UpstreamError as error:
                # the retake stands; the sweep and "forget me" clear what is left
                logger.warning("closet_old_files_kept", error=type(error).__name__)
        return reservation
