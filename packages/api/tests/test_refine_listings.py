import asyncio
import json
from datetime import UTC, datetime

import pytest
from coolhunter_api.application.cache_keys import embedding_key
from coolhunter_api.application.refine_listings import RefineListings
from coolhunter_api.platform.errors import CropExpired
from coolhunter_api.testing import (
    FakeClock,
    FakeEmbedder,
    FakeRefiner,
    FakeThumbnailFetcher,
    InMemoryCache,
    InMemoryCropStore,
    fake_garment,
    fake_listing,
)

CROP = b"crop-bytes"


def setup(fake, count=5, reject=(), embedders=None, top_n=3):
    clock = FakeClock(datetime(2026, 1, 1, tzinfo=UTC))
    cache = InMemoryCache(clock)
    crops = InMemoryCropStore(clock)
    listings = tuple(fake_listing(fake, i + 1) for i in range(count))
    images = {
        item.thumbnail_url: f"img-{i}".encode() for i, item in enumerate(listings)
    }
    images[listings[2].thumbnail_url] = CROP
    fetcher = FakeThumbnailFetcher(
        images, reject={listings[i].thumbnail_url for i in reject}
    )
    embedders = embedders or [FakeEmbedder("a"), FakeEmbedder("b")]
    use_case = RefineListings(
        fetcher, embedders, FakeRefiner(), cache, crops, top_n, 3600
    )
    ref = asyncio.run(crops.put(CROP, 600))
    garment = fake_garment(fake, "g").model_copy(update={"crop_ref": ref})
    return use_case, garment, listings, fetcher, embedders, cache, clock


def test_returns_top_n_ranked_and_exact_thumbnail_first(fake):
    use_case, garment, listings, *_ = setup(fake)
    matches = asyncio.run(use_case(garment, listings))
    assert [m.rank for m in matches] == [1, 2, 3]
    assert matches[0].listing == listings[2]


def test_second_call_reuses_cached_vectors(fake):
    use_case, garment, listings, fetcher, embedders, cache, _ = setup(fake)
    first = asyncio.run(use_case(garment, listings))
    fetched = len(fetcher.calls)
    batches = [e.batches for e in embedders]
    second = asyncio.run(use_case(garment, listings))
    assert second == first
    assert len(fetcher.calls) == fetched == len(listings)
    assert [e.batches - 1 for e in embedders] == batches
    key = embedding_key(listings[0].thumbnail_url, "a", "r0")
    assert all(isinstance(x, float) for x in json.loads(asyncio.run(cache.get(key))))


def test_each_url_is_fetched_once_and_embedded_in_one_batch(fake):
    use_case, garment, listings, fetcher, embedders, *_ = setup(fake)
    asyncio.run(use_case(garment, listings))
    assert sorted(fetcher.calls) == sorted(item.thumbnail_url for item in listings)
    assert [e.batches for e in embedders] == [2, 2]
    assert [e.images for e in embedders] == [1 + len(listings)] * 2


def test_rejected_thumbnail_is_dropped(fake):
    use_case, garment, listings, *_ = setup(fake, reject=(0,), top_n=10)
    matches = asyncio.run(use_case(garment, listings))
    assert len(matches) == 4
    assert listings[0] not in [m.listing for m in matches]


def test_all_rejected_returns_empty(fake):
    use_case, garment, listings, *_ = setup(fake, count=5, reject=range(5))
    assert asyncio.run(use_case(garment, listings)) == ()


def test_new_revision_misses_the_cache(fake):
    use_case, garment, listings, fetcher, _, cache, _ = setup(fake)
    asyncio.run(use_case(garment, listings))
    bumped = [FakeEmbedder("a", revision="r1"), FakeEmbedder("b")]
    again = RefineListings(
        fetcher, bumped, FakeRefiner(), cache, use_case._crops, 3, 3600
    )
    asyncio.run(again(garment, listings))
    assert bumped[0].images == 1 + len(listings)
    assert bumped[1].images == 1


def test_expired_crop_raises(fake):
    use_case, garment, listings, _, _, _, clock = setup(fake)
    clock.advance(601)
    with pytest.raises(CropExpired):
        asyncio.run(use_case(garment, listings))


class SlowFetcher:
    """Every fetch takes a moment; `hang` URLs never finish. Tracks in-flight fetches."""

    def __init__(self, images, hang=()):
        self._images = images
        self._hang = set(hang)
        self.active = 0
        self.max_active = 0
        self.cancelled = []

    async def fetch(self, url):
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            if url in self._hang:
                await asyncio.Event().wait()
            await asyncio.sleep(0.01)
            return self._images[url]
        except asyncio.CancelledError:
            self.cancelled.append(url)
            raise
        finally:
            self.active -= 1


def slow_setup(fake, count, hang=(), deadline=30.0):
    clock = FakeClock(datetime(2026, 1, 1, tzinfo=UTC))
    crops = InMemoryCropStore(clock)
    listings = tuple(fake_listing(fake, i + 1) for i in range(count))
    images = {
        item.thumbnail_url: f"img-{i}".encode() for i, item in enumerate(listings)
    }
    fetcher = SlowFetcher(images, hang={listings[i].thumbnail_url for i in hang})
    use_case = RefineListings(
        fetcher,
        [FakeEmbedder("a")],
        FakeRefiner(),
        InMemoryCache(clock),
        crops,
        count,
        3600,
        fetch_deadline_seconds=deadline,
    )
    ref = asyncio.run(crops.put(CROP, 600))
    garment = fake_garment(fake, "g").model_copy(update={"crop_ref": ref})
    return use_case, garment, listings, fetcher


def test_fetches_run_concurrently_but_never_more_than_eight_at_once(fake):
    use_case, garment, listings, fetcher = slow_setup(fake, 20)
    matches = asyncio.run(use_case(garment, listings))
    assert len(matches) == 20
    assert 1 < fetcher.max_active <= 8


def test_fetch_results_keep_the_listing_order(fake):
    use_case, garment, listings, _ = slow_setup(fake, 12)
    embedder_batches = []
    original = use_case._embedders[0].embed

    async def spy(images):
        embedder_batches.append(list(images))
        return await original(images)

    use_case._embedders[0].embed = spy
    asyncio.run(use_case(garment, listings))
    thumbnails = embedder_batches[1]  # batch 0 is the crop
    assert thumbnails == [f"img-{i}".encode() for i in range(12)]


def test_a_hanging_fetch_is_cut_by_the_deadline_and_the_rest_are_ranked(fake):
    use_case, garment, listings, fetcher = slow_setup(fake, 6, hang=(1,), deadline=0.1)
    matches = asyncio.run(use_case(garment, listings))
    assert len(matches) == 5
    assert listings[1] not in [m.listing for m in matches]
    assert fetcher.cancelled == [listings[1].thumbnail_url]
    assert fetcher.active == 0


def test_the_deadline_defaults_to_thirty_seconds(fake):
    clock = FakeClock(datetime(2026, 1, 1, tzinfo=UTC))
    use_case = RefineListings(
        FakeThumbnailFetcher({}),
        [],
        FakeRefiner(),
        InMemoryCache(clock),
        InMemoryCropStore(clock),
        3,
        3600,
    )
    assert use_case._fetch_deadline_seconds == 30
