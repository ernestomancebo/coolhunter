"""Deleting threads with their files: one at the user's request, and the daily purge.

A thread's files in Blob go first and its rows after, so a Blob failure leaves
the rows in place and the delete (or the next purge) can be retried; the other
order would strand files nothing points at any more.
"""

from __future__ import annotations

from datetime import timedelta

from pydantic import BaseModel, ConfigDict

from coolhunter_api.application.ports import (
    Clock,
    ColourStudyStore,
    ConversationBlobs,
    SelfieInbox,
    ThreadStore,
)

# an upload no turn took (a failed request) is swept after this long
SELFIE_MAX_AGE = timedelta(days=1)


class DeleteThread:
    """Delete one thread: its files, then its rows. An unknown thread is fine."""

    def __init__(self, threads: ThreadStore, blobs: ConversationBlobs) -> None:
        self._threads = threads
        self._blobs = blobs

    async def __call__(self, user_key: str, thread_id: str) -> None:
        """Raises UpstreamError; the thread then stays."""
        await self._blobs.delete_conversation(user_key, thread_id)
        await self._threads.delete_thread(user_key, thread_id)


class Purged(BaseModel):
    """What one purge run deleted, and how many threads it left for the next."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    threads: int
    files_failed: int
    studies: int
    selfies: int


class PurgeExpired:
    """The daily sweep: threads and Colour studies idle past the retention, and
    stale uploads."""

    def __init__(
        self,
        threads: ThreadStore,
        blobs: ConversationBlobs,
        studies: ColourStudyStore,
        inbox: SelfieInbox,
        clock: Clock,
        retention: timedelta,
        selfie_max_age: timedelta = SELFIE_MAX_AGE,
    ) -> None:
        self._threads = threads
        self._delete = DeleteThread(threads, blobs)
        self._studies = studies
        self._inbox = inbox
        self._clock = clock
        self._retention = retention
        self._selfie_max_age = selfie_max_age

    async def __call__(self) -> Purged:
        """One thread's failure never stops the sweep; a listing failure raises."""
        now = self._clock.now()
        cutoff = now - self._retention
        expired = await self._threads.expired(cutoff)
        deleted = failed = 0
        for ref in expired:
            try:
                await self._delete(ref.user_key, ref.thread_id)
            except Exception:  # noqa: BLE001 - the thread is left for the next run
                failed += 1
            else:
                deleted += 1
        studies = await self._studies.purge(cutoff)
        selfies = await self._inbox.sweep(now, self._selfie_max_age)
        return Purged(
            threads=deleted, files_failed=failed, studies=studies, selfies=selfies
        )
