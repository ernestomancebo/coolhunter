import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from coolhunter_api.application.ports import ColourStudy, ThreadMessage
from coolhunter_api.application.purge import (
    SELFIE_MAX_AGE,
    DeleteThread,
    Purged,
    PurgeExpired,
)
from coolhunter_api.platform.errors import UpstreamError
from coolhunter_api.testing import (
    FakeClock,
    FakeSelfieInbox,
    InMemoryColourStudyStore,
    InMemoryConversationBlobs,
    InMemoryThreadStore,
)

NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)
RETENTION = timedelta(days=30)
OLD = NOW - RETENTION - timedelta(days=1)
ALICE, BOB = "key-alice", "key-bob"


class OrderCheckingBlobs(InMemoryConversationBlobs):
    """Records whether the thread's rows were still there when its files went."""

    def __init__(self, threads, failing=()):
        super().__init__()
        self.threads = threads
        self.failing = set(failing)
        self.rows_present: dict[str, bool] = {}

    async def delete_conversation(self, user_key, conversation_id):
        found = await self.threads.get_thread(user_key, conversation_id)
        self.rows_present[conversation_id] = found is not None
        if conversation_id in self.failing:
            raise UpstreamError("blob down")
        await super().delete_conversation(user_key, conversation_id)


class Rig:
    def __init__(self, failing=()):
        self.threads = InMemoryThreadStore()
        self.blobs = OrderCheckingBlobs(self.threads, failing)
        self.inbox = FakeSelfieInbox()
        self.studies = InMemoryColourStudyStore()
        self.purge = PurgeExpired(
            threads=self.threads,
            blobs=self.blobs,
            studies=self.studies,
            inbox=self.inbox,
            clock=FakeClock(NOW),
            retention=RETENTION,
        )

    def seed(self):
        async def go():
            await self.threads.create_thread(ALICE, OLD, thread_id="old-a")
            await self.threads.create_thread(BOB, OLD, thread_id="old-b")
            await self.threads.create_thread(ALICE, OLD, thread_id="busy")
            await self.threads.append_message(
                ALICE,
                "busy",
                ThreadMessage(id="m", role="user", text="hi", created_at=NOW),
            )

        asyncio.run(go())

    def ids(self, user_key):
        return [t.id for t in asyncio.run(self.threads.list_threads(user_key))]


def test_files_go_before_the_rows_of_each_expired_thread():
    rig = Rig()
    rig.seed()

    purged = asyncio.run(rig.purge())

    assert purged == Purged(threads=2, files_failed=0, studies=0, selfies=0)
    assert rig.blobs.rows_present == {"old-a": True, "old-b": True}
    assert rig.ids(ALICE) == ["busy"]
    assert rig.ids(BOB) == []


def test_a_thread_whose_files_fail_keeps_its_rows_for_the_next_run():
    rig = Rig(failing={"old-a"})
    rig.seed()

    purged = asyncio.run(rig.purge())

    assert purged == Purged(threads=1, files_failed=1, studies=0, selfies=0)
    assert sorted(rig.ids(ALICE)) == ["busy", "old-a"]
    assert rig.ids(BOB) == []

    rig.blobs.failing.clear()
    assert asyncio.run(rig.purge()).threads == 1
    assert rig.ids(ALICE) == ["busy"]


def test_abandoned_colour_studies_go_with_the_old_conversations():
    rig = Rig()

    async def seed():
        await rig.studies.save(
            ALICE, ColourStudy(step="awaiting_selfie", updated_at=OLD)
        )
        await rig.studies.save(BOB, ColourStudy(step="awaiting_selfie", updated_at=NOW))

    asyncio.run(seed())

    purged = asyncio.run(rig.purge())

    assert purged.studies == 1
    assert asyncio.run(rig.studies.load(ALICE)) is None
    assert asyncio.run(rig.studies.load(BOB)) is not None


def test_stale_selfies_are_swept_with_the_selfie_max_age():
    rig = Rig()
    rig.inbox.stale = 3

    purged = asyncio.run(rig.purge())

    assert purged.selfies == 3
    assert rig.inbox.sweeps == [(NOW, SELFIE_MAX_AGE)]
    assert SELFIE_MAX_AGE == timedelta(days=1)


def test_a_thread_is_deleted_with_its_files_first():
    threads = InMemoryThreadStore()
    blobs = OrderCheckingBlobs(threads)
    asyncio.run(threads.create_thread(ALICE, NOW, thread_id="t-1"))

    asyncio.run(DeleteThread(threads, blobs)(ALICE, "t-1"))

    assert blobs.rows_present == {"t-1": True}
    assert blobs.deleted_conversations == [(ALICE, "t-1")]
    assert asyncio.run(threads.get_thread(ALICE, "t-1")) is None


def test_a_thread_whose_files_fail_is_kept_and_the_error_surfaces():
    threads = InMemoryThreadStore()
    blobs = OrderCheckingBlobs(threads, failing={"t-1"})
    asyncio.run(threads.create_thread(ALICE, NOW, thread_id="t-1"))

    with pytest.raises(UpstreamError):
        asyncio.run(DeleteThread(threads, blobs)(ALICE, "t-1"))

    assert asyncio.run(threads.get_thread(ALICE, "t-1")) is not None
