import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from coolhunter_api.application.search_listings import (
    SearchListings,
    pick_for_search,
    shorter_query,
)
from coolhunter_api.domain.description import Description
from coolhunter_api.domain.garment import Association
from coolhunter_api.platform.errors import SearchCapExhausted, SearchFailed
from coolhunter_api.testing import (
    FakeClock,
    FakeShoppingSearch,
    InMemoryCache,
    InMemoryQuotaStore,
    fake_garment,
    fake_listing,
)


def build(search):
    cache = InMemoryCache(FakeClock(datetime(2026, 1, 1, tzinfo=UTC)))
    return SearchListings(search, cache, "us", "en", 3600), cache


def test_pick_takes_top_scores_with_id_tiebreak(fake):
    scores = [0.9, 0.8, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3]
    garments = [
        fake_garment(fake, str(i), score=s).model_copy(update={"crop_ref": f"c{i}"})
        for i, s in enumerate(scores)
    ]
    chosen, skipped = pick_for_search(list(reversed(garments)), 6)
    assert [g.id for g in chosen] == ["0", "1", "2", "3", "4", "5"]
    assert [g.id for g in skipped] == ["6", "7"]


def test_pick_skips_garments_without_a_crop_and_they_use_no_slot(fake):
    with_crop = [
        fake_garment(fake, str(i), score=0.5).model_copy(update={"crop_ref": "c"})
        for i in range(2)
    ]
    bare = fake_garment(fake, "x", score=0.99)
    chosen, skipped = pick_for_search([bare, *with_crop], 2)
    assert [g.id for g in chosen] == ["0", "1"]
    assert [g.id for g in skipped] == ["x"]


def test_pick_skips_duplicates_even_with_the_best_score(fake):
    real = [
        fake_garment(fake, str(i), score=0.5).model_copy(update={"crop_ref": "c"})
        for i in range(2)
    ]
    duplicate = fake_garment(fake, "dup", person=0, score=0.99).model_copy(
        update={
            "crop_ref": "c",
            "association": Association(
                status="duplicate", person=0, share=0.9, reason="already worn"
            ),
        }
    )
    chosen, skipped = pick_for_search([duplicate, *real], 2)
    assert [g.id for g in chosen] == ["0", "1"]
    assert [g.id for g in skipped] == ["dup"]
    chosen, skipped = pick_for_search([duplicate, *real], 1)
    assert [g.id for g in chosen] == ["0"]
    assert [g.id for g in skipped] == ["dup", "1"]


def test_key_for_ignores_case_and_punctuation(fake):
    use_case, _ = build(FakeShoppingSearch())
    assert use_case.key_for(Description(text="Red shirt!")) == use_case.key_for(
        Description(text="red, shirt")
    )
    assert use_case.key_for(Description(text="red shirt")) != use_case.key_for(
        Description(text="blue shirt")
    )


def test_case_and_punctuation_variants_search_once(fake):
    search = FakeShoppingSearch(default=(fake_listing(fake, 1),))
    use_case, _ = build(search)
    first = asyncio.run(use_case(Description(text="Red cotton T-shirt")))
    second = asyncio.run(use_case(Description(text="red, cotton t-shirt!")))
    assert len(search.calls) == 1
    assert first.listings == second.listings
    assert search.calls[0][1:] == ("us", "en")


def test_is_cached_follows_the_cache(fake):
    use_case, _ = build(FakeShoppingSearch(default=(fake_listing(fake, 1),)))
    assert not asyncio.run(use_case.is_cached(Description(text="red shirt")))
    asyncio.run(use_case(Description(text="red shirt")))
    assert asyncio.run(use_case.is_cached(Description(text="red shirt")))
    assert asyncio.run(use_case.is_cached(Description(text="RED shirt.")))


def test_listings_survive_the_round_trip(fake):
    listings = (
        fake_listing(fake, 1).model_copy(update={"price": Decimal("19.90")}),
        fake_listing(fake, 2).model_copy(
            update={"price": None, "currency": None, "merchant": None}
        ),
    )
    use_case, cache = build(FakeShoppingSearch(default=listings))
    fresh = asyncio.run(use_case(Description(text="red shirt")))
    cached = asyncio.run(use_case(Description(text="red shirt")))
    assert fresh.listings == listings
    assert cached.listings == listings
    assert cached.listings[0].price == Decimal("19.90")
    assert cache.sets[0][2] == 3600
    assert cached.engine == "google_shopping"
    assert (cached.gl, cached.hl) == ("us", "en")


def test_search_failure_propagates_and_caches_nothing():
    use_case, cache = build(FakeShoppingSearch(fail_for={"red shirt"}))
    with pytest.raises(SearchFailed):
        asyncio.run(use_case(Description(text="red shirt")))
    assert cache.sets == []


def test_cached_returns_the_search_only_when_present(fake):
    use_case, _ = build(FakeShoppingSearch(default=(fake_listing(fake, 1),)))
    description = Description(text="red shirt")
    assert asyncio.run(use_case.cached(description)) is None
    searched = asyncio.run(use_case(description))
    assert asyncio.run(use_case.cached(description)) == searched


def test_a_check_reads_the_cache_once(fake):
    use_case, cache = build(FakeShoppingSearch(default=(fake_listing(fake, 1),)))
    reads = []
    original = cache.get

    async def counting(key):
        reads.append(key)
        return await original(key)

    cache.get = counting
    asyncio.run(use_case.is_cached(Description(text="red shirt")))
    asyncio.run(use_case(Description(text="blue hat")))
    assert len(reads) == 2


_LISTING = {
    "title": "t",
    "price": None,
    "currency": None,
    "merchant": None,
    "thumbnail_url": "https://x/y.jpg",
    "link": "https://x/z",
    "position": 1,
}


def _plant(cache, use_case, description, payload):
    asyncio.run(cache.set(use_case.key_for(description), payload, 3600))


@pytest.mark.parametrize(
    "payload",
    [
        "{not json",
        "",
        "null",
        '{"a": 1}',
        '[{"title": "x"}]',
        json.dumps([{**_LISTING, "surprise": 1}]),
    ],
    ids=["garbage", "empty", "null", "wrong-shape", "missing-fields", "extra-field"],
)
def test_a_corrupt_or_stale_payload_is_a_miss(fake, payload):
    use_case, cache = build(FakeShoppingSearch(default=(fake_listing(fake, 1),)))
    description = Description(text="red shirt")
    _plant(cache, use_case, description, payload)
    assert asyncio.run(use_case.cached(description)) is None
    assert asyncio.run(use_case.is_cached(description)) is False


def test_a_corrupt_payload_is_searched_again_and_overwritten(fake):
    search = FakeShoppingSearch(default=(fake_listing(fake, 1),))
    use_case, cache = build(search)
    description = Description(text="red shirt")
    _plant(cache, use_case, description, "{not json")
    fresh = asyncio.run(use_case(description))
    assert len(search.calls) == 1
    assert asyncio.run(use_case.cached(description)) == fresh


FULL = "t-shirt, red, loose fit, cotton"
SHORT = "t-shirt, red"


def build_retry(fake, by_query, cap=100):
    clock = FakeClock(datetime(2026, 1, 1, tzinfo=UTC))
    cache = InMemoryCache(clock)
    quota = InMemoryQuotaStore()
    search = FakeShoppingSearch(by_query)
    use_case = SearchListings(
        search, cache, "us", "en", 3600, quota=quota, clock=clock, monthly_cap=cap
    )
    return use_case, search, quota


def spent(quota):
    return sum(quota.used.values())


def test_shorter_query_keeps_category_and_colour():
    assert shorter_query(FULL) == SHORT
    assert shorter_query(" Dress ,navy,,midi ") == "Dress, navy"
    assert shorter_query("t-shirt, red") is None
    assert shorter_query("red t-shirt") is None


def test_empty_full_query_retries_with_the_shorter_one(fake):
    listings = (fake_listing(fake, 1),)
    use_case, search, quota = build_retry(fake, {SHORT: listings})
    result = asyncio.run(use_case(Description(text=FULL)))
    assert result.listings == listings
    assert result.description.text == FULL
    assert [call[0] for call in search.calls] == [FULL, SHORT]
    assert spent(quota) == 1
    # both queries are cached on their own: nothing more is searched or spent
    again = asyncio.run(use_case(Description(text=FULL)))
    assert again.listings == listings
    assert len(search.calls) == 2
    assert spent(quota) == 1
    assert asyncio.run(use_case.is_cached(Description(text=SHORT)))


def test_non_empty_full_query_searches_once(fake):
    use_case, search, quota = build_retry(fake, {FULL: (fake_listing(fake, 1),)})
    result = asyncio.run(use_case(Description(text=FULL)))
    assert len(result.listings) == 1
    assert [call[0] for call in search.calls] == [FULL]
    assert spent(quota) == 0


def test_both_empty_spends_two_searches(fake):
    use_case, search, quota = build_retry(fake, {})
    result = asyncio.run(use_case(Description(text=FULL)))
    assert result.listings == ()
    assert [call[0] for call in search.calls] == [FULL, SHORT]
    assert spent(quota) == 1


def test_fewer_than_three_parts_does_not_retry(fake):
    use_case, search, quota = build_retry(fake, {})
    assert asyncio.run(use_case(Description(text=SHORT))).listings == ()
    assert len(search.calls) == 1
    assert spent(quota) == 0


def test_cap_exhausted_on_the_retry_raises(fake):
    use_case, search, _ = build_retry(fake, {SHORT: (fake_listing(fake, 1),)}, cap=0)
    with pytest.raises(SearchCapExhausted):
        asyncio.run(use_case(Description(text=FULL)))
    assert [call[0] for call in search.calls] == [FULL]
