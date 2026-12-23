import asyncio

import pytest
from coolhunter_api.application.forget_me import FORGOTTEN, ForgetMe
from coolhunter_api.application.ports import ColourStudy, ConversationMessage
from coolhunter_api.domain.profile import (
    CountryFact,
    MatchPreference,
    PersonalStyleFact,
    Profile,
)
from coolhunter_api.domain.style_quiz import Affinity, StyleResult
from coolhunter_api.platform.errors import UpstreamError
from coolhunter_api.testing import (
    NOW,
    OTHER_USER,
    OWNER,
    USER,
    FakeSelfieInbox,
    InMemoryColourStudyStore,
    InMemoryConversationBlobs,
    InMemoryConversationHistory,
    InMemoryProfileStore,
)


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

    async def forget(self, user_key, owner=OWNER):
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
        await rig.fill(USER)
        kept = await rig.fill(OTHER_USER)
        text = await rig.forget(USER)
        return text, kept

    text, kept = asyncio.run(run())

    assert text == FORGOTTEN
    assert asyncio.run(rig.profiles.load(USER)) == Profile()
    assert asyncio.run(rig.studies.load(USER)) is None
    assert rig.inbox.deleted_owners == [OWNER]
    assert rig.blobs.names(USER) == ()
    assert rig.blobs.deleted_users == [USER]
    assert rig.inbox.deleted_owners == [OWNER]

    assert not asyncio.run(rig.profiles.load(OTHER_USER)).is_empty
    assert asyncio.run(rig.studies.load(OTHER_USER)) is not None
    assert [
        t.id for t in asyncio.run(rig.conversations.list_conversations(OTHER_USER))
    ] == [kept.id]
    assert rig.blobs.names(OTHER_USER) == (f"{kept.id}/boxed.png",)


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
        conversation = await rig.fill(USER)
        saved = await rig.profiles.load(USER)
        await rig.profiles.save(
            USER, saved.set(CountryFact(code="GB", confirmed_at=NOW), NOW)
        )
        assert (await rig.profiles.load(USER)).country is not None
        await rig.conversations.append_message(
            USER,
            conversation.id,
            ConversationMessage(
                id="m2",
                role="assistant",
                text="Found 3.",
                parts=(part,),
                created_at=NOW,
            ),
        )
        kept = await rig.fill(OTHER_USER)
        await rig.conversations.append_message(
            OTHER_USER,
            kept.id,
            ConversationMessage(
                id="m2", role="assistant", text="", parts=(part,), created_at=NOW
            ),
        )
        await rig.forget(USER)
        return conversation, kept

    gone, kept = asyncio.run(run())

    assert asyncio.run(rig.profiles.load(USER)).country is None
    assert asyncio.run(rig.conversations.list_conversations(USER)) == ()
    assert gone.id not in rig.conversations._messages
    assert [m.parts for m in rig.conversations._messages[kept.id] if m.parts] == [
        (part,)
    ]


def test_forget_me_removes_fragrances_parts():
    rig = Rig()
    part = {
        "type": "data-fragrances",
        "data": {
            "v": 1,
            "kind": "results",
            "search_id": "a" * 32,
            "title": "Fragrance picks",
            "items": [{"id": "p1", "house": "Maison", "name": "Name"}],
        },
    }

    async def run():
        conversation = await rig.fill(USER)
        await rig.conversations.append_message(
            USER,
            conversation.id,
            ConversationMessage(
                id="m2", role="assistant", text="", parts=(part,), created_at=NOW
            ),
        )
        await rig.forget(USER)
        return conversation

    gone = asyncio.run(run())

    assert asyncio.run(rig.conversations.list_conversations(USER)) == ()
    assert gone.id not in rig.conversations._messages


def test_forget_me_with_nothing_stored_is_fine():
    assert asyncio.run(Rig().forget(USER)) == FORGOTTEN


def test_a_failing_store_does_not_stop_the_others_and_the_error_surfaces():
    rig = Rig(blobs=InMemoryConversationBlobs(error=UpstreamError("blob down")))
    asyncio.run(rig.fill(USER))

    with pytest.raises(UpstreamError):
        asyncio.run(rig.forget(USER))

    assert asyncio.run(rig.profiles.load(USER)) == Profile()
    assert asyncio.run(rig.studies.load(USER)) is None
    assert asyncio.run(rig.conversations.list_conversations(USER)) == ()
    assert rig.inbox.deleted_owners == [OWNER]


def test_a_failing_selfie_delete_does_not_stop_the_others_and_surfaces():
    rig = Rig(inbox=FailingInbox())
    asyncio.run(rig.fill(USER))

    with pytest.raises(UpstreamError):
        asyncio.run(rig.forget(USER))

    assert asyncio.run(rig.profiles.load(USER)) == Profile()
    assert asyncio.run(rig.conversations.list_conversations(USER)) == ()
    assert rig.blobs.deleted_users == [USER]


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
        await hunts.add(USER, "a wedding dress", NOW)
        await hunts.add(OTHER_USER, "sneakers", NOW)
        await forget_me(USER, OWNER)
        return (
            await hunts.open_hunts(USER),
            await hunts.open_hunts(OTHER_USER),
            working.forgotten,
        )

    mine, theirs, forgotten = asyncio.run(scenario())
    assert mine == [] and len(theirs) == 1
    assert forgotten == [USER]


def test_forget_me_removes_a_personal_style():
    rig = Rig()
    style = PersonalStyleFact(
        version=1,
        answers=(),
        result=StyleResult(
            affinities=(Affinity(archetype="classic", percent=100.0),),
            primary=("classic",),
            secondary=(),
            liked=(),
            avoided=(),
        ),
        confirmed_at=NOW,
    )

    async def run():
        await rig.profiles.save(USER, Profile().set(style, NOW))
        await rig.forget(USER)

    asyncio.run(run())

    assert asyncio.run(rig.profiles.load(USER)) == Profile()


def test_forget_me_empties_a_profile_stored_with_dropped_clothing_preferences():

    rig = Rig()
    legacy = Profile.model_validate(
        {
            "clothing_preferences": {"department": "womens"},
            "department": "womens",
        }
    )

    async def run():
        await rig.profiles.save(USER, legacy)
        await rig.forget(USER)

    asyncio.run(run())

    assert asyncio.run(rig.profiles.load(USER)) == Profile()


def test_forget_me_removes_fragrance_preferences():
    from coolhunter_api.domain.fragrance_quiz import FragranceAnswers, derive_affinities
    from coolhunter_api.domain.profile import FragranceFact

    rig = Rig()
    answers = FragranceAnswers(
        version=1,
        notes=("citrus",),
        moods=("unsure",),
        impressions=("unsure",),
        occasions=("unsure",),
        projection="unsure",
    )
    fact = FragranceFact(
        version=1, confirmed_at=NOW, preferences=derive_affinities(answers, ())
    )

    async def run():
        await rig.profiles.save(USER, Profile().set(fact, NOW))
        await rig.forget(USER)

    asyncio.run(run())
    assert asyncio.run(rig.profiles.load(USER)) == Profile()


def test_forget_me_removes_stated_scents():
    from coolhunter_api.domain.profile import ScentNote, ScentsFact

    rig = Rig()
    scents = ScentsFact(liked=(ScentNote(note="rose"),), confirmed_at=NOW)

    async def run():
        await rig.profiles.save(USER, Profile().set(scents, NOW))
        await rig.forget(USER)

    asyncio.run(run())
    assert asyncio.run(rig.profiles.load(USER)) == Profile()
