import asyncio
from datetime import UTC, datetime

import pytest
from coolhunter_api.application.forget_me import FORGOTTEN, ForgetMe
from coolhunter_api.application.ports import ColourStudy, ConversationMessage
from coolhunter_api.domain.profile import CountryFact, MatchPreference, Profile
from coolhunter_api.platform.errors import UpstreamError
from coolhunter_api.testing import (
    FakeSelfieInbox,
    InMemoryColourStudyStore,
    InMemoryConversationBlobs,
    InMemoryConversationHistory,
    InMemoryProfileStore,
)

NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)
ME = "user-key-me"
OTHER = "user-key-other"
ME_OWNER = "user_2me"


class FailingInbox(FakeSelfieInbox):
    async def delete_all(self, owner):
        raise UpstreamError("blob down")


class Rig:
    def __init__(self, blobs=None, inbox=None):
        self.profiles = InMemoryProfileStore()
        self.conversations = InMemoryConversationHistory()
        self.studies = InMemoryColourStudyStore()
        self.blobs = blobs or InMemoryConversationBlobs()
        self.inbox = inbox or FakeSelfieInbox()
        self.forget_me = ForgetMe(
            self.profiles, self.conversations, self.studies, self.blobs, self.inbox
        )

    async def forget(self, user_key, owner=ME_OWNER):
        return await self.forget_me(user_key, owner)

    async def fill(self, user_key):
        profile = Profile().set(MatchPreference(value="style", confirmed_at=NOW), NOW)
        await self.profiles.save(user_key, profile)
        await self.studies.save(
            user_key, ColourStudy(step="awaiting_selfie", updated_at=NOW)
        )
        conversation = await self.conversations.create_conversation(user_key, NOW)
        await self.conversations.append_message(
            user_key,
            conversation.id,
            ConversationMessage(id="m1", role="user", text="hi", created_at=NOW),
        )
        self.blobs.put(user_key, conversation.id, "boxed.png")
        return conversation


def test_forget_me_clears_every_store_for_the_user_only():
    rig = Rig()

    async def run():
        await rig.fill(ME)
        kept = await rig.fill(OTHER)
        text = await rig.forget(ME)
        return text, kept

    text, kept = asyncio.run(run())

    assert text == FORGOTTEN
    assert asyncio.run(rig.profiles.load(ME)) == Profile()
    assert asyncio.run(rig.studies.load(ME)) is None
    assert rig.inbox.deleted_owners == [ME_OWNER]
    assert rig.blobs.names(ME) == ()
    assert rig.blobs.deleted_users == [ME]
    assert rig.inbox.deleted_owners == [ME_OWNER]

    assert not asyncio.run(rig.profiles.load(OTHER)).is_empty
    assert asyncio.run(rig.studies.load(OTHER)) is not None
    assert [t.id for t in asyncio.run(rig.conversations.list_conversations(OTHER))] == [
        kept.id
    ]
    assert rig.blobs.names(OTHER) == (f"{kept.id}/boxed.png",)


def test_forget_me_removes_products_parts():
    rig = Rig()
    part = {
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

    async def run():
        conversation = await rig.fill(ME)
        saved = await rig.profiles.load(ME)
        await rig.profiles.save(
            ME, saved.set(CountryFact(code="GB", confirmed_at=NOW), NOW)
        )
        assert (await rig.profiles.load(ME)).country is not None
        await rig.conversations.append_message(
            ME,
            conversation.id,
            ConversationMessage(
                id="m2",
                role="assistant",
                text="Found 3.",
                parts=(part,),
                created_at=NOW,
            ),
        )
        kept = await rig.fill(OTHER)
        await rig.conversations.append_message(
            OTHER,
            kept.id,
            ConversationMessage(
                id="m2", role="assistant", text="", parts=(part,), created_at=NOW
            ),
        )
        await rig.forget(ME)
        return conversation, kept

    gone, kept = asyncio.run(run())

    assert asyncio.run(rig.profiles.load(ME)).country is None
    assert asyncio.run(rig.conversations.list_conversations(ME)) == ()
    assert gone.id not in rig.conversations._messages
    assert [m.parts for m in rig.conversations._messages[kept.id] if m.parts] == [
        (part,)
    ]


def test_forget_me_with_nothing_stored_is_fine():
    assert asyncio.run(Rig().forget(ME)) == FORGOTTEN


def test_a_failing_store_does_not_stop_the_others_and_the_error_surfaces():
    rig = Rig(blobs=InMemoryConversationBlobs(error=UpstreamError("blob down")))
    asyncio.run(rig.fill(ME))

    with pytest.raises(UpstreamError):
        asyncio.run(rig.forget(ME))

    assert asyncio.run(rig.profiles.load(ME)) == Profile()
    assert asyncio.run(rig.studies.load(ME)) is None
    assert asyncio.run(rig.conversations.list_conversations(ME)) == ()
    assert rig.inbox.deleted_owners == [ME_OWNER]


def test_a_failing_selfie_delete_does_not_stop_the_others_and_surfaces():
    rig = Rig(inbox=FailingInbox())
    asyncio.run(rig.fill(ME))

    with pytest.raises(UpstreamError):
        asyncio.run(rig.forget(ME))

    assert asyncio.run(rig.profiles.load(ME)) == Profile()
    assert asyncio.run(rig.conversations.list_conversations(ME)) == ()
    assert rig.blobs.deleted_users == [ME]


def test_it_also_deletes_the_hunts_and_the_working_memory_of_the_model_led_shopper():
    import asyncio

    from coolhunter_api.testing import InMemoryHuntStore

    class Working:
        def __init__(self):
            self.forgotten = []

        async def forget(self, user_key):
            self.forgotten.append(user_key)

    async def scenario():
        hunts, working = InMemoryHuntStore(), Working()
        world = Rig()
        forget_me = ForgetMe(
            world.profiles,
            world.conversations,
            world.studies,
            world.blobs,
            world.inbox,
            hunts=hunts,
            working=working,
        )
        await hunts.add(ME, "a wedding dress", NOW)
        await hunts.add(OTHER, "sneakers", NOW)
        await forget_me(ME, ME_OWNER)
        return (
            await hunts.open_hunts(ME),
            await hunts.open_hunts(OTHER),
            working.forgotten,
        )

    mine, theirs, forgotten = asyncio.run(scenario())
    assert mine == [] and len(theirs) == 1
    assert forgotten == [ME]
