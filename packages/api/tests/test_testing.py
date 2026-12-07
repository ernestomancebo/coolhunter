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
