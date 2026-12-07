import asyncio
from datetime import UTC, datetime
from decimal import Decimal

from coolhunter_api.application.chat_tools import (
    BandsResult,
    ChatTools,
    FilterResult,
    Forgotten,
    NarrowResult,
    Refusal,
    SearchResult,
    ShowResultsResult,
)
from coolhunter_api.application.search_listings import SearchListings
from coolhunter_api.domain.conversation import StoredGarment, StoredListing
from coolhunter_api.domain.listing import Listing
from coolhunter_api.testing import (
    FakeClock,
    FakeShoppingSearch,
    InMemoryCache,
    InMemoryConversationStore,
    InMemoryQuotaStore,
)

T0 = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
KEY = "k"
WIDE = [20, 30, 45, 60, 80, 110, 150, 210]


def stored(garment_id, prices):
    return tuple(
        StoredListing(
            id=f"{garment_id}-{rank}",
            title=f"Item {rank}",
            price=Decimal(p) if p is not None else None,
            currency="USD" if p is not None else None,
            merchant="Shop",
            link=f"https://shop.example/{garment_id}/{rank}",
            rank=rank,
            score=1 - rank / 100,
        )
        for rank, p in enumerate(prices, start=1)
    )


def garment(garment_id, listings, status="found"):
    return StoredGarment(
        id=garment_id,
        person_label="Person 1",
        class_name="top",
        description="white shirt, white",
        status=status,
        listing_ids=tuple(x.id for x in listings),
    )


def serp(position, price=25, title="Result"):
    return Listing(
        title=f"{title} {position}",
        price=Decimal(price),
        currency="USD",
        merchant="Shop",
        thumbnail_url="https://img.example/t.jpg",
        link=f"https://shop.example/c/{position}",
        position=position,
    )


class Env:
    def __init__(self, search=None, cap=10, max_searches=2):
        self.clock = FakeClock(T0)
        self.store = InMemoryConversationStore()
        self.quota = InMemoryQuotaStore()
        self.search = search or FakeShoppingSearch(default=(serp(2), serp(1)))
        use_case = SearchListings(
            self.search,
            InMemoryCache(self.clock),
            "us",
            "en",
            3600,
            quota=self.quota,
            clock=self.clock,
            monthly_cap=cap,
        )
        self.tools = ChatTools(
            self.store, KEY, use_case, self.quota, self.clock, cap, max_searches
        )

    def seed(self, garments_prices):
        garments, listings = [], []
        for gid, prices in garments_prices.items():
            rows = stored(gid, prices)
            listings.extend(rows)
            garments.append(garment(gid, rows, "found" if rows else "not_found"))
        run(self.store.start_session(KEY, garments, listings, T0))


def run(coro):
    return asyncio.run(coro)


def call(env, name, *args, **kwargs):
    return run(getattr(env.tools, name)(*args, **kwargs))


def no_url(result):
    assert "http" not in repr(result)


def test_show_results_lists_top_n_with_ids():
    env = Env()
    env.seed({1: WIDE, 2: []})
    result = call(env, "show_results")
    assert isinstance(result, ShowResultsResult)
    first, second = result.garments
    assert [x.id for x in first.listings] == ["1-1", "1-2", "1-3"]
    assert first.person_label == "Person 1" and first.status == "found"
    assert first.listings[0].merchant == "Shop"
    assert second.status == "not_found" and second.listings == ()
    only = call(env, "show_results", [1], n=5)
    assert len(only.garments) == 1 and len(only.garments[0].listings) == 5
    no_url(result)


def test_show_results_with_nothing_stored_is_empty():
    assert call(Env(), "show_results") == ShowResultsResult(garments=())


def test_unknown_garment_is_a_refusal_everywhere():
    env = Env()
    env.seed({1: WIDE})
    for name, args in [
        ("show_results", ([9],)),
        ("price_bands", (9,)),
        ("filter_by_budget", (9, 1)),
        ("search_description", (9, "red dress")),
    ]:
        result = call(env, name, *args)
        assert isinstance(result, Refusal) and result.reason == "unknown_garment"
    assert env.quota.used == {}
    empty = Env()
    assert call(empty, "price_bands", 1).reason == "unknown_garment"


def test_price_bands_wide():
    env = Env()
    env.seed({1: WIDE})
    result = call(env, "price_bands", 1)
    assert isinstance(result, BandsResult)
    assert [b.index for b in result.bands] == [1, 2, 3]
    assert result.bands[0].low == 20 and result.bands[-1].high == 210
    assert {b.currency for b in result.bands} == {"USD"}
    no_url(result)


def test_price_bands_narrow():
    env = Env()
    env.seed({1: [20, 21, 22, 23, 24, 25, 25], 2: [20, 40, 60], 3: [None] * 7})
    for gid in (1, 2, 3):
        result = call(env, "price_bands", gid)
        assert isinstance(result, NarrowResult) and result.reason
    assert isinstance(call(env, "filter_by_budget", 2, band_index=1), NarrowResult)


def test_price_bands_records_the_garments_offered_bands_this_turn():
    env = Env()
    env.seed({1: WIDE, 2: [20, 21, 22, 23, 24, 25, 25], 3: WIDE})
    assert env.tools.banded == ()
    for gid in (3, 2, 9, 1, 3):
        call(env, "price_bands", gid)
    assert env.tools.banded == (3, 1)


def test_filter_by_band_records_budget():
    env = Env()
    env.seed({1: WIDE})
    result = call(env, "filter_by_budget", 1, band_index=3)
    assert isinstance(result, FilterResult) and not result.nearest
    assert result.listings and all(x.price >= 80 for x in result.listings)
    state = run(env.store.load(KEY))
    assert state.budget.band_index == 3 and state.budget.garment_id == 1
    no_url(result)


def test_filter_by_band_out_of_range_is_refused():
    env = Env()
    env.seed({1: WIDE})
    result = call(env, "filter_by_budget", 1, band_index=3 + 1)
    assert isinstance(result, Refusal) and result.reason == "bad_budget"


def test_filter_by_max_price_in_rank_order():
    env = Env()
    env.seed({1: [80, 20, 45, 150, 30]})
    result = call(env, "filter_by_budget", 1, max_price=Decimal(50), n=2)
    assert [x.id for x in result.listings] == ["1-2", "1-3"]
    assert not result.nearest
    state = run(env.store.load(KEY))
    assert state.budget.max_price == 50


def test_filter_by_max_price_nothing_under_shows_nearest():
    env = Env()
    env.seed({1: [80, 60, 150]})
    result = call(env, "filter_by_budget", 1, max_price=Decimal(10))
    assert [x.id for x in result.listings] == ["1-2"]
    assert result.nearest


def test_filter_needs_exactly_one_limit():
    env = Env()
    env.seed({1: WIDE})
    both = call(env, "filter_by_budget", 1, band_index=1, max_price=Decimal(5))
    neither = call(env, "filter_by_budget", 1)
    zero = call(env, "filter_by_budget", 1, max_price=Decimal(0))
    assert all(isinstance(r, Refusal) for r in (both, neither, zero))
    assert run(env.store.load(KEY)).budget is None


def test_search_description_stores_ranked_by_position_and_records():
    env = Env()
    env.seed({1: WIDE})
    result = call(env, "search_description", 1, "  red   linen dress ")
    assert isinstance(result, SearchResult) and result.status == "found"
    assert [x.id for x in result.listings] == ["1-c1-1", "1-c1-2"]
    assert [x.title for x in result.listings] == ["Result 1", "Result 2"]
    assert env.search.calls[0][0] == "red linen dress"
    assert sum(env.quota.used.values()) == 1
    state = run(env.store.load(KEY))
    assert state.garments[0].listing_ids == ("1-c1-1", "1-c1-2")
    assert state.garments[0].status == "found"
    assert state.listings["1-c1-1"].link == "https://shop.example/c/1"
    assert [c.text for c in state.corrections] == ["red linen dress"]
    assert "1-1" not in state.listings
    no_url(result)


def test_search_description_nothing_found_marks_not_found():
    env = Env(search=FakeShoppingSearch(default=()))
    env.seed({1: WIDE})
    result = call(env, "search_description", 1, "unicorn")
    assert result.status == "not_found" and result.listings == ()
    state = run(env.store.load(KEY))
    assert state.garments[0].status == "not_found"
    assert len(state.corrections) == 1


def test_second_correction_ids_do_not_collide():
    env = Env()
    env.seed({1: WIDE})
    call(env, "search_description", 1, "red dress")
    result = call(env, "search_description", 1, "blue dress")
    assert result.listings[0].id == "1-c2-1"


def test_third_search_in_a_turn_is_refused_without_quota():
    env = Env()
    env.seed({1: WIDE})
    call(env, "search_description", 1, "red dress")
    call(env, "search_description", 1, "blue dress")
    used = dict(env.quota.used)
    third = call(env, "search_description", 1, "green dress")
    assert isinstance(third, Refusal) and third.reason == "too_many_searches"
    assert env.quota.used == used and len(env.search.calls) == 2


def test_quota_exhausted_is_a_refusal():
    env = Env(cap=0)
    env.seed({1: WIDE})
    result = call(env, "search_description", 1, "red dress")
    assert isinstance(result, Refusal) and result.reason == "quota"
    assert env.search.calls == []
    assert run(env.store.load(KEY)).corrections == ()


def test_shorter_retry_counts_against_quota():
    env = Env(search=FakeShoppingSearch(default=()), cap=1)
    env.seed({1: WIDE})
    result = call(env, "search_description", 1, "linen dress, red, loose, linen")
    assert isinstance(result, Refusal) and result.reason == "quota"
    assert sum(env.quota.used.values()) == 1
    roomy = Env(search=FakeShoppingSearch(default=()), cap=5)
    roomy.seed({1: WIDE})
    call(roomy, "search_description", 1, "linen dress, red, loose, linen")
    assert sum(roomy.quota.used.values()) == 2


def test_empty_and_long_text_are_refused_without_spending():
    env = Env()
    env.seed({1: WIDE})
    for text in ("", "   ", "x" * 121):
        result = call(env, "search_description", 1, text)
        assert isinstance(result, Refusal) and result.reason == "bad_input"
    assert env.quota.used == {} and env.search.calls == []
    assert isinstance(call(env, "search_description", 1, "x" * 120), SearchResult)


def test_forget_me_clears_the_store():
    env = Env()
    env.seed({1: WIDE})
    result = call(env, "forget_me")
    assert isinstance(result, Forgotten)
    assert run(env.store.load(KEY)) is None
    no_url(result)


def test_parallel_searches_cannot_overspend_the_cap():
    env = Env()
    env.seed({1: WIDE})

    async def three():
        return await asyncio.gather(
            *(env.tools.search_description(1, f"dress {i}") for i in range(3))
        )

    results = run(three())
    assert sum(isinstance(r, SearchResult) for r in results) == 2
    assert [r.reason for r in results if isinstance(r, Refusal)] == [
        "too_many_searches"
    ]
    assert len(env.search.calls) == 2 and sum(env.quota.used.values()) == 2
    ids = {x.id for r in results if isinstance(r, SearchResult) for x in r.listings}
    assert len(ids) == 4


def test_quota_refusal_gives_the_slot_back_but_a_failure_keeps_it():
    env = Env(cap=0, max_searches=1)
    env.seed({1: WIDE})
    assert call(env, "search_description", 1, "a").reason == "quota"
    assert call(env, "search_description", 1, "b").reason == "quota"
    failing = Env(search=FakeShoppingSearch(fail_for={"a"}), cap=5, max_searches=1)
    failing.seed({1: WIDE})
    assert call(failing, "search_description", 1, "a").reason == "search_failed"
    assert call(failing, "search_description", 1, "b").reason == "too_many_searches"
    assert sum(failing.quota.used.values()) == 1


def mixed():
    rows = []
    spec = [
        (200, "EUR"),
        (30, "USD"),
        (5000, "JPY"),
        (60, "USD"),
        (None, None),
        (90, "usd"),
        (40, "EUR"),
    ]
    for rank, (p, c) in enumerate(spec, start=1):
        rows.append(
            StoredListing(
                id=f"1-{rank}",
                title="t",
                price=Decimal(p) if p else None,
                currency=c,
                merchant=None,
                link="x",
                rank=rank,
                score=None,
            )
        )
    return rows


def test_max_price_stays_in_the_main_currency():
    env = Env()
    rows = mixed()
    run(env.store.start_session(KEY, [garment(1, rows)], rows, T0))
    result = call(env, "filter_by_budget", 1, max_price=Decimal(70))
    assert result.currency == "USD"
    assert [x.id for x in result.listings] == ["1-2", "1-4"]
    near = call(env, "filter_by_budget", 1, max_price=Decimal(10))
    assert near.nearest and [x.id for x in near.listings] == ["1-2"]


def test_non_finite_max_price_is_refused():
    env = Env()
    env.seed({1: WIDE})
    for bad in (Decimal("NaN"), Decimal("Infinity")):
        result = call(env, "filter_by_budget", 1, max_price=bad)
        assert isinstance(result, Refusal) and result.reason == "bad_budget"


def test_urls_are_scrubbed_from_titles_and_merchants():
    env = Env()
    rows = [
        StoredListing(
            id="1-1",
            title="Dress https://x.example/a www.deal.com  shop.example.com blue",
            price=Decimal(20),
            currency="USD",
            merchant="www.shop.example.com",
            link="https://x",
            rank=1,
            score=None,
        )
    ]
    run(env.store.start_session(KEY, [garment(1, rows)], rows, T0))
    result = call(env, "show_results")
    assert result.garments[0].listings[0].title == "Dress blue"
    assert result.garments[0].listings[0].merchant == ""
    text = repr(result)
    assert "http" not in text and "www." not in text and ".com/" not in text
