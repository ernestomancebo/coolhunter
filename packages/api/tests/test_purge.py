import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from coolhunter_api.application.ports import ColourStudy, ConversationMessage
from coolhunter_api.application.purge import (
    SELFIE_MAX_AGE,
    DeleteConversation,
    Purged,
    PurgeExpired,
)
from coolhunter_api.platform.errors import UpstreamError
from coolhunter_api.testing import (
    FakeClock,
    FakeSelfieInbox,
    InMemoryColourStudyStore,
    InMemoryConversationBlobs,
    InMemoryConversationHistory,
)

NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)
RETENTION = timedelta(days=30)
OLD = NOW - RETENTION - timedelta(days=1)
ALICE, BOB = "key-alice", "key-bob"


class OrderCheckingBlobs(InMemoryConversationBlobs):
    """Records whether the conversation's rows were still there when its files went."""

    def __init__(self, conversations, failing=()):
        super().__init__()
        self.conversations = conversations
        self.failing = set(failing)
        self.rows_present: dict[str, bool] = {}

    async def delete_conversation(self, user_key, conversation_id):
        found = await self.conversations.get_conversation(user_key, conversation_id)
        self.rows_present[conversation_id] = found is not None
        if conversation_id in self.failing:
            raise UpstreamError("blob down")
        await super().delete_conversation(user_key, conversation_id)


class Rig:
    def __init__(self, failing=()):
        self.conversations = InMemoryConversationHistory()
        self.blobs = OrderCheckingBlobs(self.conversations, failing)
        self.inbox = FakeSelfieInbox()
        self.studies = InMemoryColourStudyStore()
        self.purge = PurgeExpired(
            conversations=self.conversations,
            blobs=self.blobs,
            studies=self.studies,
            inbox=self.inbox,
            clock=FakeClock(NOW),
            retention=RETENTION,
        )

    def seed(self):
        async def go():
            await self.conversations.create_conversation(
                ALICE, OLD, conversation_id="old-a"
            )
            await self.conversations.create_conversation(
                BOB, OLD, conversation_id="old-b"
            )
            await self.conversations.create_conversation(
                ALICE, OLD, conversation_id="busy"
            )
            await self.conversations.append_message(
                ALICE,
                "busy",
                ConversationMessage(id="m", role="user", text="hi", created_at=NOW),
            )

        asyncio.run(go())

    def ids(self, user_key):
        return [
            t.id for t in asyncio.run(self.conversations.list_conversations(user_key))
        ]


def test_files_go_before_the_rows_of_each_expired_conversation():
    rig = Rig()
    rig.seed()

    purged = asyncio.run(rig.purge())

    assert purged == Purged(conversations=2, files_failed=0, studies=0, selfies=0)
    assert rig.blobs.rows_present == {"old-a": True, "old-b": True}
    assert rig.ids(ALICE) == ["busy"]
    assert rig.ids(BOB) == []


def test_a_conversation_whose_files_fail_keeps_its_rows_for_the_next_run():
    rig = Rig(failing={"old-a"})
    rig.seed()

    purged = asyncio.run(rig.purge())

    assert purged == Purged(conversations=1, files_failed=1, studies=0, selfies=0)
    assert sorted(rig.ids(ALICE)) == ["busy", "old-a"]
    assert rig.ids(BOB) == []

    rig.blobs.failing.clear()
    assert asyncio.run(rig.purge()).conversations == 1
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


def test_a_conversation_is_deleted_with_its_files_first():
    conversations = InMemoryConversationHistory()
    blobs = OrderCheckingBlobs(conversations)
    asyncio.run(conversations.create_conversation(ALICE, NOW, conversation_id="t-1"))

    asyncio.run(DeleteConversation(conversations, blobs)(ALICE, "t-1"))

    assert blobs.rows_present == {"t-1": True}
    assert blobs.deleted_conversations == [(ALICE, "t-1")]
    assert asyncio.run(conversations.get_conversation(ALICE, "t-1")) is None


def test_a_conversation_whose_files_fail_is_kept_and_the_error_surfaces():
    conversations = InMemoryConversationHistory()
    blobs = OrderCheckingBlobs(conversations, failing={"t-1"})
    asyncio.run(conversations.create_conversation(ALICE, NOW, conversation_id="t-1"))

    with pytest.raises(UpstreamError):
        asyncio.run(DeleteConversation(conversations, blobs)(ALICE, "t-1"))

    assert asyncio.run(conversations.get_conversation(ALICE, "t-1")) is not None


PRODUCTS_PART = {
    "type": "data-products",
    "data": {
        "query": "linen shirt",
        "filters": {"country": "US"},
        "cursor": None,
        "items": [
            {"product_id": "gid://shopify/p/test-1", "variant_id": "gid://x/v/1"}
        ],
    },
}


def test_purge_removes_conversation_with_products_part():
    rig = Rig()

    async def go():
        await rig.conversations.create_conversation(ALICE, OLD, conversation_id="old")
        await rig.conversations.append_message(
            ALICE,
            "old",
            ConversationMessage(
                id="m",
                role="assistant",
                text="Found 3.",
                parts=(PRODUCTS_PART,),
                created_at=OLD,
            ),
        )
        return await rig.purge()

    purged = asyncio.run(go())

    assert purged.conversations == 1
    assert rig.ids(ALICE) == []
    assert asyncio.run(rig.conversations.get_conversation(ALICE, "old")) is None
    assert "old" not in rig.conversations._messages
