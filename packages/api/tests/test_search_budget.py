import asyncio
from datetime import UTC, datetime

import pytest
from coolhunter_api.application.search_budget import SearchBudget
from coolhunter_api.application.search_listings import SearchListings
from coolhunter_api.domain.description import Description
from coolhunter_api.platform.errors import SearchCapExhausted
from coolhunter_api.testing import (
    FakeClock,
    FakeShoppingSearch,
    InMemoryCache,
    InMemoryQuotaStore,
    fake_garment,
    fake_listing,
)


class Rig:
    def __init__(self, fake, monthly_cap=100):
        self.fake = fake
        self.clock = FakeClock(datetime(2026, 3, 15, tzinfo=UTC))
        self.cache = InMemoryCache(self.clock)
        self.quota = InMemoryQuotaStore()
        self.shop = FakeShoppingSearch(default=(fake_listing(fake, 1),))
        self.search = SearchListings(self.shop, self.cache, "us", "en", 3600)
        self.budget = SearchBudget(self.search, self.quota, self.clock, monthly_cap)

    def garments(self, texts):
        chosen = [fake_garment(self.fake, str(i)) for i in range(len(texts))]
        described = {g.id: Description(text=t) for g, t in zip(chosen, texts)}
        return chosen, described

    def reserve(self, texts):
        chosen, described = self.garments(texts)
        return chosen, asyncio.run(self.budget.reserve(chosen, described))


def test_each_distinct_key_takes_one_unit(fake):
    rig = Rig(fake)
    chosen, (allowed, notes) = rig.reserve(["red shirt", "Red shirt!", "blue hat"])
    assert allowed == chosen
    assert notes == {}
    assert rig.quota.calls == [("2026-03", 2, 100)]


def test_cache_hits_are_free_and_always_allowed(fake):
    rig = Rig(fake, monthly_cap=0)
    asyncio.run(rig.search(Description(text="red shirt")))
    chosen, (allowed, notes) = rig.reserve(["red shirt"])
    assert allowed == chosen
    assert notes == {}
    assert rig.quota.calls == []


def test_partial_grant_searches_the_best_keys_and_notes_the_rest(fake):
    rig = Rig(fake, monthly_cap=1)
    chosen, (allowed, notes) = rig.reserve(["a one", "a one", "b two", "c three"])
    assert [g.id for g in allowed] == ["0", "1"]
    assert notes == {
        g.id: f"garment {g.id} not searched: monthly search cap reached"
        for g in chosen[2:]
    }
    assert rig.quota.calls == [("2026-03", 3, 1)]


def test_zero_grant_with_a_miss_raises(fake):
    rig = Rig(fake, monthly_cap=0)
    with pytest.raises(SearchCapExhausted):
        rig.reserve(["red shirt"])


def test_garments_without_a_description_are_ignored(fake):
    rig = Rig(fake)
    chosen = [fake_garment(fake, "0")]
    allowed, notes = asyncio.run(rig.budget.reserve(chosen, {}))
    assert (allowed, notes) == ([], {})
    assert rig.quota.calls == []


def test_period_follows_the_clock(fake):
    rig = Rig(fake)
    rig.reserve(["red shirt"])
    rig.clock.advance(20 * 86400)
    rig.reserve(["blue hat"])
    assert [c[0] for c in rig.quota.calls] == ["2026-03", "2026-04"]


def test_a_corrupt_cache_entry_reserves_like_a_miss(fake):
    rig = Rig(fake, monthly_cap=100)
    description = Description(text="red shirt")
    asyncio.run(rig.cache.set(rig.search.key_for(description), "{not json", 3600))
    chosen, (allowed, _) = rig.reserve(["red shirt"])
    assert allowed == chosen
    assert rig.quota.calls == [("2026-03", 1, 100)]
