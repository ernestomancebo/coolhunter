import asyncio

import pytest
from coolhunter_api.application.fragrance_discovery import FragranceDiscovery
from coolhunter_api.domain.fragrance import FragranceProfile
from coolhunter_api.domain.fragrance_quiz import Favorite, FragranceAnswers
from coolhunter_api.platform.errors import (
    FragranceCatalogUnavailable,
    InvalidFragranceQuiz,
)


def answers(**changes):
    return FragranceAnswers(
        **(
            {
                "version": 1,
                "favourites": (),
                "notes": ("citrus",),
                "moods": ("unsure",),
                "impressions": ("unsure",),
                "occasions": ("unsure",),
                "projection": "unsure",
                "avoids": (),
            }
            | changes
        )
    )


def scent(id, tags=("citrus",)):
    return FragranceProfile(id=id, house="House", name=id, accords=tags)


class Catalog:
    def __init__(self, fail=False):
        self.calls = []
        self.active = 0
        self.peak = 0
        self.fail = fail

    async def search(self, query=None, accord=None, occasion=None, *, limit=15):
        self.calls.append(("search", query, accord, occasion, limit))
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await asyncio.sleep(0)
            if self.fail:
                raise FragranceCatalogUnavailable()
            return (scent("candidate"),)
        finally:
            self.active -= 1

    async def lookup(self, provider_id, *, label=None):
        self.calls.append(("lookup", provider_id))
        return scent(provider_id)

    async def similar(self, profile, *, limit=10):
        self.calls.append(("similar", profile.id, limit))
        return (scent("candidate"), scent("related"))


def test_catalog_preview_matches_real_candidates_deduplicated():
    catalog = Catalog()
    result = asyncio.run(
        FragranceDiscovery(catalog).preview(
            answers(
                favourites=(Favorite(provider_id="f", label="F"),),
                notes=("citrus", "green", "woods"),
            )
        )
    )
    assert result.availability == "ready"
    assert [m.fragrance.id for m in result.matches] == ["candidate", "related"]
    assert [c[0] for c in catalog.calls].count("lookup") == 1
    assert [c[0] for c in catalog.calls].count("similar") == 1
    assert len(catalog.calls) <= 10
    assert catalog.peak <= 3


def test_provider_failure_still_yields_local_affinity_and_no_fabricated_matches():
    result = asyncio.run(FragranceDiscovery(Catalog(fail=True)).preview(answers()))
    assert result.availability == "unavailable"
    assert result.preferences.title == "Fresh"
    assert result.matches == ()


def test_partial_failure_keeps_successful_matches():
    result = asyncio.run(
        FragranceDiscovery(Catalog(fail=True)).preview(
            answers(favourites=(Favorite(provider_id="f", label="F"),))
        )
    )
    assert result.availability == "partial"
    assert len(result.matches) == 2


def test_fragrance_free_does_not_call_catalog_even_with_favourite():
    catalog = Catalog()
    state = answers(
        avoids=("no-fragrance",), favourites=(Favorite(provider_id="f", label="F"),)
    )
    result = asyncio.run(FragranceDiscovery(catalog).preview(state))
    assert result.preferences.title == "Fragrance-free"
    assert catalog.calls == []


def test_favourites_query_bounded_and_not_sent_when_invalid():
    catalog = Catalog()
    service = FragranceDiscovery(catalog)
    with pytest.raises(InvalidFragranceQuiz):
        asyncio.run(service.search_favorites("x"))
    assert not catalog.calls
    assert (
        asyncio.run(service.search_favorites("  some perfume  "))[0].id == "candidate"
    )
    assert catalog.calls[0][-1] == 10


def test_discovery_deadline_cancels_slow_work_and_preserves_partial():
    class Slow(Catalog):
        async def search(self, query=None, accord=None, occasion=None, *, limit=15):
            if accord == "citrus":
                return (scent("fast"),)
            try:
                await asyncio.sleep(1)
            finally:
                self.calls.append(("cancelled", accord))

    catalog = Slow()
    result = asyncio.run(
        FragranceDiscovery(catalog, timeout=0.02).preview(
            answers(notes=("citrus", "woods"))
        )
    )
    assert result.availability == "partial"
    assert [m.fragrance.id for m in result.matches] == ["fast"]
    assert ("cancelled", "woody") in catalog.calls


def test_confirm_preferences_use_only_favourite_lookup():
    catalog = Catalog()
    state = answers(favourites=(Favorite(provider_id="f", label="F"),))
    result = asyncio.run(FragranceDiscovery(catalog).preferences(state))
    assert result.title == "Fresh"
    assert catalog.calls == [("lookup", "f")]


def test_unsure_notes_search_skips_avoided_tags_and_orders_by_evidence():
    catalog = Catalog()
    asyncio.run(
        FragranceDiscovery(catalog).preview(
            answers(notes=("unsure",), moods=("fresh",), avoids=("citrus",))
        )
    )
    accords = [c[2] for c in catalog.calls if c[0] == "search"]
    assert "citrus" not in accords
    assert accords == ["green", "aquatic"]


def test_unsure_notes_prefer_tags_implied_by_more_selections():
    catalog = Catalog()
    asyncio.run(
        FragranceDiscovery(catalog).preview(
            answers(
                notes=("unsure",),
                moods=("comfort", "calm"),
                impressions=("understated",),
            )
        )
    )
    accords = [c[2] for c in catalog.calls if c[0] == "search"]
    assert accords == ["woody", "musky", "aquatic"]


def test_three_favourites_and_three_notes_stay_bounded():
    catalog = Catalog()
    asyncio.run(
        FragranceDiscovery(catalog).preview(
            answers(
                favourites=tuple(
                    Favorite(provider_id=f"f{i}", label=f"F{i}") for i in range(3)
                ),
                notes=("citrus", "green", "woods"),
            )
        )
    )
    assert len(catalog.calls) <= 10
    assert catalog.peak <= 3
