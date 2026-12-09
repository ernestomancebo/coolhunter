import asyncio
import re
import subprocess
import sys
from datetime import UTC, datetime

import pytest
from coolhunter_api.application.ports import (
    Cache,
    Clock,
    CropStore,
    Described,
    Describer,
    Embedder,
    GarmentFinder,
    PersonCropper,
    PersonDescriber,
    QuotaStore,
    Refiner,
    ShoppingSearch,
    ThumbnailFetcher,
)
from coolhunter_api.platform.errors import DescriberFailed, ThumbnailRejected
from coolhunter_api.testing import (
    FakeClock,
    FakeDescriber,
    FakeEmbedder,
    FakeGarmentFinder,
    FakePersonCropper,
    FakePersonDescriber,
    FakeRefiner,
    FakeShoppingSearch,
    FakeThumbnailFetcher,
    InMemoryCache,
    InMemoryCropStore,
    InMemoryQuotaStore,
    fake_finding,
    fake_listing,
)

START = datetime(2026, 12, 4, tzinfo=UTC)


@pytest.mark.parametrize(
    ("make", "port"),
    [
        (lambda: FakeClock(START), Clock),
        (lambda: InMemoryCache(FakeClock(START)), Cache),
        (InMemoryQuotaStore, QuotaStore),
        (lambda: InMemoryCropStore(FakeClock(START)), CropStore),
        (FakeGarmentFinder, GarmentFinder),
        (FakeDescriber, Describer),
        (FakePersonDescriber, PersonDescriber),
        (FakePersonCropper, PersonCropper),
        (lambda: FakeShoppingSearch(), ShoppingSearch),
        (lambda: FakeThumbnailFetcher({}), ThumbnailFetcher),
        (FakeEmbedder, Embedder),
        (FakeRefiner, Refiner),
    ],
)
def test_every_fake_implements_its_port(make, port):
    assert isinstance(make(), port)


def test_fake_finding_is_deterministic_with_unique_ids(fake):
    from faker import Faker

    other = Faker()
    other.seed_instance(0)
    first = fake_finding(fake)
    assert first == fake_finding(other)
    ids = [found.garment.id for found in first.garments]
    assert len(ids) == len(set(ids)) == 7
    assert all(re.fullmatch(r"\d+(-s\d+)?", i) for i in ids)


def test_cache_honours_ttl_and_logs_calls():
    clock = FakeClock(START)
    cache = InMemoryCache(clock)

    async def run():
        await cache.set("k", "v", 10)
        before = await cache.get("k")
        clock.advance(10)
        return before, await cache.get("k")

    assert asyncio.run(run()) == ("v", None)
    assert cache.sets == [("k", "v", 10)]
    assert cache.gets == ["k", "k"]


def test_quota_grants_up_to_the_limit():
    store = InMemoryQuotaStore()

    async def run():
        one = [await store.reserve("2026-12", 1, 3) for _ in range(4)]
        big = await store.reserve("2027-01", 5, 3)
        return one, big, await store.reserve("2027-02", 1, 3)

    assert asyncio.run(run()) == ([1, 1, 1, 0], 3, 1)
    assert store.used == {"2026-12": 3, "2027-01": 3, "2027-02": 1}
    assert len(store.calls) == 6


def test_quota_is_atomic_under_concurrency():
    store = InMemoryQuotaStore()

    async def run():
        grants = await asyncio.gather(*(store.reserve("p", 1, 30) for _ in range(50)))
        return sum(grants)

    assert asyncio.run(run()) == 30


def test_crop_store_expires_crops():
    clock = FakeClock(START)
    store = InMemoryCropStore(clock)

    async def run():
        ref = await store.put(b"abc", 60)
        before = await store.get(ref)
        clock.advance(60)
        return ref, before, await store.get(ref)

    assert asyncio.run(run()) == ("crop-1", b"abc", None)
    assert store.ttls == [60]


def test_embedder_vectors_are_unit_norm_and_stable():
    embedder = FakeEmbedder()
    one, two, three = asyncio.run(embedder.embed([b"a", b"a", b"b"]))
    assert one == two != three
    assert len(one) == 8
    assert sum(x * x for x in one) == pytest.approx(1.0)
    assert (embedder.batches, embedder.images) == (1, 3)


def test_refiner_ranks_the_identical_thumbnail_first(fake):
    embedder = FakeEmbedder()
    images = {f"https://x/{i}": fake.binary(32) for i in range(5)}
    listings = [fake_listing(fake, i + 1) for i in range(5)]
    listings = [
        listing.model_copy(update={"thumbnail_url": url})
        for listing, url in zip(listings, images, strict=True)
    ]
    target = list(images.values())[3]

    async def run():
        crop = {"fake": (await embedder.embed([target]))[0]}
        vectors = await embedder.embed(list(images.values()))
        candidates = [
            (lst, {"fake": v}) for lst, v in zip(listings, vectors, strict=True)
        ]
        return await FakeRefiner().rank(crop, candidates, 3)

    matches = asyncio.run(run())
    assert matches[0].listing.thumbnail_url == "https://x/3"
    assert [m.rank for m in matches] == [1, 2, 3]


def test_describer_uses_texts_and_fails_for_listed_hashes():
    from coolhunter_api.application.cache_keys import crop_hash

    describer = FakeDescriber(
        texts={crop_hash(b"a"): "blue jeans"}, fail_for={crop_hash(b"bad")}
    )

    async def run():
        return await describer.describe(b"a", 50, "pants"), await describer.describe(
            b"z", 50, None
        )

    assert asyncio.run(run()) == (
        Described(text="blue jeans", visibility="clear"),
        Described(text="red cotton t-shirt", visibility="clear"),
    )
    assert describer.calls == [(crop_hash(b"a"), "pants"), (crop_hash(b"z"), None)]
    with pytest.raises(DescriberFailed):
        asyncio.run(describer.describe(b"bad", 50, None))


def test_thumbnail_fetcher_rejects_unknown_urls():
    fetcher = FakeThumbnailFetcher({"u": b"x", "r": b"y"}, reject={"r"})
    assert asyncio.run(fetcher.fetch("u")) == b"x"
    for url in ("r", "nope"):
        with pytest.raises(ThumbnailRejected):
            asyncio.run(fetcher.fetch(url))
    assert fetcher.calls == ["u", "r", "nope"]


def test_testing_imports_without_faker():
    code = "import sys; sys.modules['faker'] = None; import coolhunter_api.testing"
    result = subprocess.run(
        [sys.executable, "-c", code], check=False, capture_output=True
    )
    assert result.returncode == 0, result.stderr


def test_agent_reply_limits():
    from coolhunter_api.application.ports import AgentReply
    from pydantic import ValidationError

    reply = AgentReply(text="hi", listing_ids=("1-1",))
    assert reply.listing_ids == ("1-1",)
    assert AgentReply(text="hi").listing_ids == ()
    with pytest.raises(ValidationError):
        AgentReply(text="x" * 801)
    with pytest.raises(ValidationError):
        AgentReply(text="hi", listing_ids=tuple(str(i) for i in range(10)))
    with pytest.raises(ValidationError):
        reply.text = "changed"  # type: ignore[misc]


def test_scripted_chat_agent_replies_in_order_and_records_calls():
    from coolhunter_api.application.ports import AgentReply, ChatAgent
    from coolhunter_api.testing import ScriptedChatAgent

    first = AgentReply(text="Here are your picks.", listing_ids=("1-1",))
    second = AgentReply(text="Under 80, these.")
    agent = ScriptedChatAgent([first, second])
    assert isinstance(agent, ChatAgent)
    tools = object()

    async def run():
        return [
            await agent.reply(state=None, new_text=None, event="photo", tools=tools),
            await agent.reply(
                state=None, new_text="under 80", event="text", tools=tools
            ),
            await agent.reply(state=None, new_text="more", event="text", tools=tools),
        ]

    assert asyncio.run(run()) == [first, second, second]
    assert [(c.new_text, c.event) for c in agent.calls] == [
        (None, "photo"),
        ("under 80", "text"),
        ("more", "text"),
    ]
    assert agent.calls[0].tools is tools


def test_scripted_chat_agent_raises_its_error():
    from coolhunter_api.platform.errors import ChatFailed
    from coolhunter_api.testing import ScriptedChatAgent

    agent = ScriptedChatAgent(error=ChatFailed(""))
    with pytest.raises(ChatFailed):
        asyncio.run(agent.reply(state=None, new_text="hi", event="text", tools=None))
    assert len(agent.calls) == 1


# --- the shopper's fakes


def _shopper_fakes():
    from coolhunter_api.application import ports
    from coolhunter_api.testing import (
        FakeFaceAnalyser,
        FakeSelfieInbox,
        InMemoryColourStudyStore,
        InMemoryConversationBlobs,
        InMemoryConversationHistory,
        InMemoryProfileStore,
        ScriptedIntentReader,
        ScriptedStylist,
    )

    return [
        (InMemoryProfileStore, ports.ProfileStore),
        (InMemoryConversationHistory, ports.ConversationHistory),
        (InMemoryColourStudyStore, ports.ColourStudyStore),
        (FakeSelfieInbox, ports.SelfieInbox),
        (FakeFaceAnalyser, ports.FaceAnalyser),
        (ScriptedIntentReader, ports.IntentReader),
        (ScriptedStylist, ports.Stylist),
        (InMemoryConversationBlobs, ports.ConversationBlobs),
    ]


@pytest.mark.parametrize(("make", "port"), _shopper_fakes())
def test_every_shopper_fake_implements_its_port(make, port):
    assert isinstance(make(), port)


def test_profile_store_returns_an_empty_profile_until_saved_and_after_forget():
    from coolhunter_api.domain.profile import MatchPreference, Profile
    from coolhunter_api.testing import InMemoryProfileStore

    store = InMemoryProfileStore()
    profile = Profile().set(MatchPreference(value="exact", confirmed_at=START), START)

    async def run():
        empty = await store.load("a")
        await store.save("a", profile)
        saved = await store.load("a"), await store.load("b")
        await store.forget("a")
        return empty, saved, await store.load("a")

    assert asyncio.run(run()) == (Profile(), (profile, Profile()), Profile())
    assert store.saves == [("a", profile)]


def _message(id, text="hi", role="user", at=START, parts=()):
    from coolhunter_api.application.ports import ConversationMessage

    return ConversationMessage(id=id, role=role, text=text, parts=parts, created_at=at)


def test_conversation_store_keeps_conversations_per_user_newest_activity_first():
    from datetime import timedelta

    from coolhunter_api.testing import InMemoryConversationHistory

    store = InMemoryConversationHistory()
    later = START + timedelta(hours=1)

    async def run():
        first = await store.create_conversation("a", START)
        second = await store.create_conversation("a", START, title="Colours")
        other = await store.create_conversation("b", START)
        await store.append_message("a", first.id, _message("m1", at=later))
        return first, second, other

    first, second, other = asyncio.run(run())
    assert (first.id, second.id, other.id) == (
        "conversation-1",
        "conversation-2",
        "conversation-3",
    )
    assert (first.title, first.archived, first.created_at) == (None, False, START)
    listed = asyncio.run(store.list_conversations("a"))
    assert [t.id for t in listed] == [first.id, second.id]
    assert listed[0].updated_at == later
    assert asyncio.run(store.get_conversation("a", other.id)) is None
    assert asyncio.run(store.get_conversation("b", other.id)) == other


def test_conversation_store_renames_archives_and_deletes():
    from coolhunter_api.platform.errors import ConversationNotFound
    from coolhunter_api.testing import InMemoryConversationHistory

    store = InMemoryConversationHistory()

    async def run():
        conversation = await store.create_conversation("a", START)
        await store.rename_conversation("a", conversation.id, "  Winter coat  ")
        await store.set_archived("a", conversation.id, True)
        renamed = await store.get_conversation("a", conversation.id)
        await store.set_archived("a", conversation.id, False)
        unarchived = await store.get_conversation("a", conversation.id)
        await store.delete_conversation("a", conversation.id)
        await store.delete_conversation("a", conversation.id)
        return renamed, unarchived, await store.get_conversation("a", conversation.id)

    renamed, unarchived, gone = asyncio.run(run())
    assert (renamed.title, renamed.archived, renamed.updated_at) == (
        "Winter coat",
        True,
        START,
    )
    assert unarchived.archived is False
    assert gone is None
    for call in (
        store.rename_conversation("a", "conversation-1", "x"),
        store.set_archived("a", "conversation-1", True),
        store.load_messages("a", "conversation-1"),
        store.append_message("a", "conversation-1", _message("m1")),
    ):
        with pytest.raises(ConversationNotFound):
            asyncio.run(call)


def test_conversation_store_hides_conversations_of_other_users():
    from coolhunter_api.platform.errors import ConversationNotFound
    from coolhunter_api.testing import InMemoryConversationHistory

    store = InMemoryConversationHistory()
    conversation = asyncio.run(store.create_conversation("a", START))
    with pytest.raises(ConversationNotFound):
        asyncio.run(store.load_messages("b", conversation.id))
    with pytest.raises(ConversationNotFound):
        asyncio.run(store.rename_conversation("b", conversation.id, "mine now"))
    asyncio.run(store.delete_conversation("b", conversation.id))
    assert asyncio.run(store.get_conversation("a", conversation.id)) == conversation


def test_conversation_store_appends_messages_in_order_and_replaces_by_id():
    from coolhunter_api.testing import InMemoryConversationHistory

    store = InMemoryConversationHistory()
    swatch = {"type": "data-palette", "data": {"season": "Soft Autumn"}}

    async def run():
        conversation = await store.create_conversation("a", START)
        await store.append_message("a", conversation.id, _message("m1", "hi"))
        await store.append_message(
            "a",
            conversation.id,
            _message("m2", "Soft Autumn", "assistant", parts=(swatch,)),
        )
        await store.append_message("a", conversation.id, _message("m1", "hello"))
        return await store.load_messages("a", conversation.id)

    messages = asyncio.run(run())
    assert [(m.id, m.text) for m in messages] == [
        ("m1", "hello"),
        ("m2", "Soft Autumn"),
    ]
    assert messages[1].parts == (swatch,)


def test_conversation_message_rules():
    from coolhunter_api.application.ports import Conversation
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        _message("")
    with pytest.raises(ValidationError):
        _message("m1", role="system")
    with pytest.raises(ValidationError):
        _message("m1", at=datetime(2026, 1, 1))
    with pytest.raises(ValidationError):
        _message("m1", parts=({"bytes": object()},))
    with pytest.raises(ValidationError):
        Conversation(id="t", title=" ", created_at=START, updated_at=START)


def test_conversation_store_lists_expired_conversations_and_keeps_them():
    from datetime import timedelta

    from coolhunter_api.application.ports import ConversationRef
    from coolhunter_api.testing import InMemoryConversationHistory

    store = InMemoryConversationHistory()
    cutoff = START + timedelta(days=30)

    async def run():
        old = await store.create_conversation("a", START)
        busy = await store.create_conversation("b", START)
        await store.append_message("b", busy.id, _message("m1", at=cutoff))
        return old, await store.expired(cutoff)

    old, expired = asyncio.run(run())
    assert expired == (ConversationRef(user_key="a", conversation_id=old.id),)
    assert asyncio.run(store.list_conversations("a")) == (old,)


def test_selfie_inbox_sweep_records_the_call_and_returns_stale():
    from datetime import timedelta

    from coolhunter_api.testing import FakeSelfieInbox

    inbox = FakeSelfieInbox()
    inbox.stale = 2
    assert asyncio.run(inbox.sweep(START, timedelta(days=1))) == 2
    assert inbox.sweeps == [(START, timedelta(days=1))]


def test_conversation_store_forget_drops_only_that_user():
    from coolhunter_api.testing import InMemoryConversationHistory

    store = InMemoryConversationHistory()

    async def run():
        await store.create_conversation("a", START)
        kept = await store.create_conversation("b", START)
        await store.forget("a")
        return kept

    kept = asyncio.run(run())
    assert asyncio.run(store.list_conversations("a")) == ()
    assert asyncio.run(store.list_conversations("b")) == (kept,)


def test_colour_study_store_saves_loads_and_clears():
    from coolhunter_api.application.ports import ColourStudy
    from coolhunter_api.testing import InMemoryColourStudyStore

    store = InMemoryColourStudyStore()
    study = ColourStudy(step="awaiting_selfie", updated_at=START)

    async def run():
        before = await store.load("a")
        await store.save("a", study)
        loaded = await store.load("a"), await store.load("b")
        await store.clear("a")
        await store.clear("a")
        return before, loaded, await store.load("a")

    assert asyncio.run(run()) == (None, (study, None), None)


def test_colour_study_store_purges_idle_studies():
    from datetime import timedelta

    from coolhunter_api.application.ports import ColourStudy
    from coolhunter_api.testing import InMemoryColourStudyStore

    store = InMemoryColourStudyStore()
    cutoff = START + timedelta(days=30)

    async def run():
        await store.save("a", ColourStudy(step="awaiting_selfie", updated_at=START))
        await store.save("b", ColourStudy(step="awaiting_selfie", updated_at=cutoff))
        return await store.purge(cutoff), await store.load("a"), await store.load("b")

    purged, a, b = asyncio.run(run())
    assert (purged, a) == (1, None)
    assert b is not None


def test_selfie_inbox_returns_the_bytes_and_deletes_them_first():
    from coolhunter_api.testing import FakeSelfieInbox

    inbox = FakeSelfieInbox(images={"selfies/u1/a.jpg": b"jpeg"})
    assert asyncio.run(inbox.take("selfies/u1/a.jpg", "u1")) == b"jpeg"
    assert asyncio.run(inbox.take("selfies/u1/b.jpg", "u1")) == inbox.content
    assert inbox.takes == [("selfies/u1/a.jpg", "u1"), ("selfies/u1/b.jpg", "u1")]
    assert inbox.deleted == ["selfies/u1/a.jpg", "selfies/u1/b.jpg"]


def test_selfie_inbox_deletes_even_when_the_read_fails():
    from coolhunter_api.platform.errors import InvalidPhoto
    from coolhunter_api.testing import FakeSelfieInbox

    inbox = FakeSelfieInbox(error=InvalidPhoto("not an image"))
    with pytest.raises(InvalidPhoto):
        asyncio.run(inbox.take("selfies/u1/a.jpg", "u1"))
    assert inbox.deleted == ["selfies/u1/a.jpg"]


@pytest.mark.parametrize(
    "pathname",
    ["selfies/u2/a.jpg", "conversations/u1/a.jpg", "selfies/u1/../u2/a.jpg", "a.jpg"],
)
def test_selfie_inbox_refuses_other_prefixes_and_deletes_nothing(pathname):
    from coolhunter_api.platform.errors import InvalidPhoto
    from coolhunter_api.testing import FakeSelfieInbox

    inbox = FakeSelfieInbox()
    with pytest.raises(InvalidPhoto):
        asyncio.run(inbox.take(pathname, "u1"))
    assert inbox.deleted == []


def test_selfie_inbox_delete_all_records_the_owner():
    from coolhunter_api.testing import FakeSelfieInbox

    inbox = FakeSelfieInbox()
    asyncio.run(inbox.delete_all("u1"))
    assert inbox.deleted_owners == ["u1"]
    assert inbox.takes == []


def test_selfie_inbox_discards_unread_and_only_the_owners():
    from coolhunter_api.testing import FakeSelfieInbox

    inbox = FakeSelfieInbox()
    asyncio.run(inbox.discard("selfies/u1/a.jpg", "u1"))
    asyncio.run(inbox.discard("selfies/u2/a.jpg", "u1"))
    assert inbox.discards == [("selfies/u1/a.jpg", "u1"), ("selfies/u2/a.jpg", "u1")]
    assert inbox.deleted == ["selfies/u1/a.jpg"]
    assert inbox.takes == []


def test_face_analyser_returns_its_samples_or_raises():
    from coolhunter_api.platform.errors import NoFaceFound
    from coolhunter_api.testing import FakeFaceAnalyser

    analyser = FakeFaceAnalyser()
    samples = asyncio.run(analyser.analyse(b"img"))
    assert samples.balanced_by is None
    assert analyser.calls == [b"img"]
    failing = FakeFaceAnalyser(error=NoFaceFound("none"))
    with pytest.raises(NoFaceFound):
        asyncio.run(failing.analyse(b"img"))
    assert failing.calls == [b"img"]


def test_scripted_intent_reader_reads_in_order_and_records_calls():
    from coolhunter_api.application.ports import Intent, IntentContext
    from coolhunter_api.testing import ScriptedIntentReader

    first, second = Intent(kind="colour_study"), Intent(kind="help")
    reader = ScriptedIntentReader([first, second])
    context = IntentContext(study_step="awaiting_selfie", has_image=True)

    async def run():
        return [await reader.read(t, context) for t in ("a", "b", "c")]

    assert asyncio.run(run()) == [first, second, second]
    assert reader.calls == [("a", context), ("b", context), ("c", context)]
    assert asyncio.run(ScriptedIntentReader().read("x", IntentContext())).kind == "help"


def test_intent_rules():
    from coolhunter_api.application.ports import Intent
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Intent(kind="shop")
    intent = Intent(kind="pick", persons=(2,), garments=("the jacket",))
    assert intent.facts.is_empty
    assert intent.query is None


def test_conversation_blobs_delete_one_conversation_or_all_of_a_user():
    from coolhunter_api.testing import InMemoryConversationBlobs

    blobs = InMemoryConversationBlobs()
    blobs.put("a", "t1", "boxed.png")
    blobs.put("a", "t2", "crop-1.png")
    blobs.put("b", "t1", "boxed.png")

    asyncio.run(blobs.delete_conversation("a", "t1"))
    assert blobs.names("a") == ("t2/crop-1.png",)
    asyncio.run(blobs.delete_user("a"))
    assert blobs.names("a") == ()
    assert blobs.names("b") == ("t1/boxed.png",)
    assert blobs.deleted_conversations == [("a", "t1")]
    assert blobs.deleted_users == ["a"]


def test_scripted_classifier_answers_in_order_and_records_calls():
    from coolhunter_api.application.ports import IntentClassifier
    from coolhunter_api.testing import ScriptedClassifier

    scripted = ScriptedClassifier(choices=("a", None), confirms=(True, False))
    intents = {"a": "first"}

    async def run():
        return [
            await scripted.choose("q", "r", intents),
            await scripted.choose("q", "r2", intents),
            await scripted.choose("q", "r3", intents),
            await scripted.confirm("q", "r"),
            await scripted.confirm("q", "r2"),
            await scripted.confirm("q", "r3", instructions="named?"),
        ]

    assert isinstance(scripted, IntentClassifier)
    assert asyncio.run(run()) == ["a", None, None, True, False, False]
    assert scripted.calls[0] == ("choose", "q", "r", {"a": "first"})
    assert scripted.calls[3] == ("confirm", "q", "r", None)
    assert scripted.calls[5] == ("confirm", "q", "r3", "named?")


def test_scripted_classifier_with_nothing_preset_answers_none():
    from coolhunter_api.testing import ScriptedClassifier

    scripted = ScriptedClassifier()

    assert asyncio.run(scripted.choose("q", "r", {})) is None
    assert asyncio.run(scripted.confirm("q", "r")) is None


def test_scripted_classifier_raises_its_error():
    from coolhunter_api.platform.errors import UpstreamError
    from coolhunter_api.testing import ScriptedClassifier

    scripted = ScriptedClassifier(error=UpstreamError(""))

    with pytest.raises(UpstreamError):
        asyncio.run(scripted.choose("q", "r", {}))
    with pytest.raises(UpstreamError):
        asyncio.run(scripted.confirm("q", "r"))
    assert [c[0] for c in scripted.calls] == ["choose", "confirm"]
