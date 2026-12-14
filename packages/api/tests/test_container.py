import asyncio
from datetime import UTC, datetime

import pytest
from coolhunter_api.container import ApplicationContainer
from coolhunter_api.domain.match import MatchReport
from coolhunter_api.platform.settings import Settings
from coolhunter_api.testing import (
    FakeClock,
    FakeDescriber,
    FakeEmbedder,
    FakeGarmentFinder,
    FakeRefiner,
    FakeShoppingSearch,
    FakeThumbnailFetcher,
    InMemoryCache,
    InMemoryCropStore,
    InMemoryQuotaStore,
    fake_finding,
    fake_listing,
    fake_photo,
)


@pytest.fixture
def wired(clean_env, fake):
    clock = FakeClock(datetime(2026, 3, 15, tzinfo=UTC))
    crops = InMemoryCropStore(clock)
    listings = tuple(fake_listing(fake, i) for i in range(1, 4))
    container = ApplicationContainer()
    container.platform.settings.override(
        Settings(_env_file=None, max_garments_per_photo=2, crop_ttl_seconds=123)
    )
    container.adapters.finder.override(FakeGarmentFinder(fake_finding(fake, 2, 3, 2)))
    container.adapters.describer.override(FakeDescriber(default="a red coat"))
    container.adapters.shopping_search.override(FakeShoppingSearch(default=listings))
    container.adapters.thumbnail_fetcher.override(FakeThumbnailFetcher({}))
    container.adapters.embedders.override([FakeEmbedder()])
    container.adapters.refiner.override(FakeRefiner())
    container.adapters.cache.override(InMemoryCache(clock))
    container.adapters.crop_store.override(crops)
    container.adapters.quota_store.override(InMemoryQuotaStore())
    container.crops = crops
    return container


def test_match_outfit_uses_the_overridden_settings(wired, fake):
    report = asyncio.run(wired.match_outfit()(fake_photo(fake)))

    assert isinstance(report, MatchReport)
    results = [*(g for p in report.people for g in p.garments), *report.unassigned]
    searched = [r for r in results if r.description is not None]
    assert len(searched) == 2


def test_match_outfit_without_a_serpapi_key_raises(clean_env):
    container = ApplicationContainer()
    container.platform.settings.override(Settings(_env_file=None))

    with pytest.raises(RuntimeError, match="COOLHUNTER_SERPAPI_KEY"):
        container.match_outfit()


def test_find_garments_stores_crops_with_the_settings_ttl(wired, fake):
    asyncio.run(wired.find_garments()(fake_photo(fake)))

    assert wired.crops.ttls
    assert set(wired.crops.ttls) == {123}


def test_resolutions_share_the_settings_singleton(wired):
    first = wired.match_outfit()
    second = wired.match_outfit()

    assert first is not second
    assert wired.platform.settings() is wired.platform.settings()


def test_report_versions_come_from_the_adapters(wired, fake):
    report = asyncio.run(wired.match_outfit()(fake_photo(fake)))

    assert report.versions.segmenter == "fake-finder"
    assert report.versions.embedders == (("fake", "r0"),)
    assert report.versions.vlm_model == "fake-vlm"
    assert report.versions.search_engine == "google_shopping"


def test_container_picks_redis_when_url_set(clean_env):
    from coolhunter_api.application.catalog_cache import CachedCatalog
    from coolhunter_api.container import ShopperContainer
    from coolhunter_api.infrastructure.redis_catalog_cache import RedisCatalogCache

    clean_env.setenv("COOLHUNTER_CATALOG_REDIS_URL", "redis://127.0.0.1:6380/0")
    container = ShopperContainer()
    cache = container.cached_catalog()
    assert isinstance(cache, RedisCatalogCache)
    assert not isinstance(cache, CachedCatalog)


def test_container_picks_in_process_when_unset(clean_env):
    from coolhunter_api.application.catalog_cache import CachedCatalog
    from coolhunter_api.container import ShopperContainer

    clean_env.setenv("COOLHUNTER_CATALOG_REDIS_URL", "")
    assert isinstance(ShopperContainer().cached_catalog(), CachedCatalog)
