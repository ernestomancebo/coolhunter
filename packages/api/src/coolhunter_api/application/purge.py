"""Deleting conversations with their files: one at the user's request, and the
daily purge.

A conversation's files in Blob go first and its rows after, so a Blob failure leaves
the rows in place and the delete (or the next purge) can be retried; the other
order would strand files nothing points at any more. The closet is swept by its own
rules (closet.ClosetSweep).
"""

from __future__ import annotations

from datetime import datetime, timedelta

import structlog
from pydantic import BaseModel, ConfigDict

from coolhunter_api.application.closet import ClosetSweep
from coolhunter_api.application.ports import (
    Clock,
    ColourStudyStore,
    ConversationBlobs,
    ConversationHistory,
    PendingSearches,
    SelfieInbox,
)

# an upload no turn took (a failed request) is swept after this long
SELFIE_MAX_AGE = timedelta(days=1)

logger = structlog.get_logger()


class DeleteConversation:
    """Delete one conversation: its files, then its rows. An unknown one is fine."""

    def __init__(
        self, conversations: ConversationHistory, blobs: ConversationBlobs
    ) -> None:
        self._conversations = conversations
        self._blobs = blobs

    async def __call__(self, user_key: str, conversation_id: str) -> None:
        """Raises UpstreamError; the conversation then stays."""
        await self._blobs.delete_conversation(user_key, conversation_id)
        await self._conversations.delete_conversation(user_key, conversation_id)


class Purged(BaseModel):
    """What one purge run deleted, and how many conversations it left for the next."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    conversations: int
    files_failed: int
    studies: int
    selfies: int
    # garment searches the model-led shopper held pending past the retention
    pending_searches: int = 0
    # closet photos and cutouts
    closet_files: int = 0


class PurgeExpired:
    """The daily sweep: conversations, Colour studies and the model-led shopper's
    pending garment searches idle past the retention, stale uploads and the closet's
    leftovers."""

    def __init__(
        self,
        conversations: ConversationHistory,
        blobs: ConversationBlobs,
        studies: ColourStudyStore,
        inbox: SelfieInbox,
        clock: Clock,
        retention: timedelta,
        selfie_max_age: timedelta = SELFIE_MAX_AGE,
        pending: PendingSearches | None = None,
        closet: ClosetSweep | None = None,
    ) -> None:
        self._conversations = conversations
        self._delete = DeleteConversation(conversations, blobs)
        self._studies = studies
        self._inbox = inbox
        self._clock = clock
        self._retention = retention
        self._selfie_max_age = selfie_max_age
        self._pending = pending
        self._closet = closet

    async def __call__(self) -> Purged:
        """One conversation's failure never stops the sweep; a listing failure
        raises."""
        now = self._clock.now()
        # first, so no other sweep's failure keeps a photo longer
        closet_files = await self._sweep_closet(now)
        cutoff = now - self._retention
        expired = await self._conversations.expired(cutoff)
        deleted = failed = 0
        for ref in expired:
            try:
                await self._delete(ref.user_key, ref.conversation_id)
            except Exception:  # noqa: BLE001 - left for the next run
                failed += 1
            else:
                deleted += 1
        studies = await self._studies.purge(cutoff)
        selfies = await self._inbox.sweep(now, self._selfie_max_age)
        pending = (
            0 if self._pending is None else await self._pending.expire_pending(cutoff)
        )
        return Purged(
            conversations=deleted,
            files_failed=failed,
            studies=studies,
            selfies=selfies,
            pending_searches=pending,
            closet_files=closet_files,
        )

    async def _sweep_closet(self, now: datetime) -> int:
        if self._closet is None:
            return 0
        try:
            return await self._closet(now)
        except Exception as error:  # noqa: BLE001 - the other sweeps still run
            logger.warning("closet_sweep_failed", error=type(error).__name__)
            return 0
