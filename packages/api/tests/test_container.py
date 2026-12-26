import asyncio
from datetime import UTC, datetime

import pytest
from coolhunter_api.container import ApplicationContainer
from coolhunter_api.domain.match import MatchReport
from coolhunter_api.infrastructure.container import ShopperAdaptersContainer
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

    clean_env.setenv("COOLHUNTER_CACHE_REDIS_URL", "redis://127.0.0.1:6380/0")
    container = ShopperContainer()
    cache = container.cached_catalog()
    assert isinstance(cache, RedisCatalogCache)
    assert not isinstance(cache, CachedCatalog)


def test_container_picks_in_process_when_unset(clean_env):
    from coolhunter_api.application.catalog_cache import CachedCatalog
    from coolhunter_api.container import ShopperContainer

    clean_env.setenv("COOLHUNTER_CACHE_REDIS_URL", "")
    assert isinstance(ShopperContainer().cached_catalog(), CachedCatalog)


def test_the_agent_flag_off_keeps_the_sql_stores(clean_env):
    from coolhunter_api.container import ShopperContainer
    from coolhunter_api.infrastructure.pg_stores import SqlProfileStore

    clean_env.setenv("COOLHUNTER_DATABASE_URL", "postgresql://u:p@127.0.0.1/db")
    adapters = ShopperContainer().adapters
    assert adapters.agent_memory() is None
    assert adapters.hunts() is None
    assert isinstance(adapters.profiles(), SqlProfileStore)


def test_the_agent_flag_on_builds_the_memory_and_the_store_backed_stores(clean_env):
    import asyncio

    from coolhunter_api.container import ShopperContainer
    from coolhunter_api.infrastructure.store_stores import (
        StoreColourStudyStore,
        StoreHuntStore,
        StoreProfileStore,
    )

    clean_env.setenv("COOLHUNTER_DATABASE_URL", "postgresql://u:p@127.0.0.1/db")
    clean_env.setenv("COOLHUNTER_AGENT_ENABLED", "true")

    async def build():
        # the saver binds to the running loop, so it is built inside the lifespan
        adapters = ShopperContainer().adapters
        memory = adapters.agent_memory()
        assert memory is not None
        # built, not opened: nothing reaches the network before the first request
        assert memory.pool.closed
        return (
            adapters.hunts(),
            adapters.profiles(),
            adapters.studies(),
            adapters.closers(),
        )

    hunts, profiles, studies, closers = asyncio.run(build())
    assert isinstance(hunts, StoreHuntStore)
    assert isinstance(profiles, StoreProfileStore)
    assert isinstance(studies, StoreColourStudyStore)
    assert closers  # the pool is closed on shutdown


def test_the_container_builds_the_fragrance_discovery_and_closes_its_client(clean_env):
    from coolhunter_api.container import ShopperContainer
    from coolhunter_api.infrastructure.tenml_mcp import TenMLDiscovery

    clean_env.setenv("COOLHUNTER_TENML_MCP_URL", "https://mcp.example.test/mcp")

    async def build():
        adapters = ShopperContainer().adapters
        discovery = adapters.fragrance_discovery()
        client = discovery._client
        assert not client.is_closed
        for close in adapters.closers():
            await close()
        return discovery, client

    discovery, client = asyncio.run(build())
    assert isinstance(discovery, TenMLDiscovery)
    assert discovery._url == "https://mcp.example.test/mcp"
    assert client.timeout.read == 8.0  # the shared catalog timeout
    assert client.is_closed


def test_the_fragrance_advisor_is_built_only_with_its_flag(clean_env):
    from coolhunter_api.application.fragrance_advisor import FragranceAdvisor
    from coolhunter_api.container import _fragrance_advisor
    from coolhunter_api.platform.settings import Settings
    from coolhunter_api.testing import NOW, FakeClock, FakeFragranceDiscovery

    built: list[object] = []

    def discovery():
        built.append(FakeFragranceDiscovery())
        return built[-1]

    off = Settings(_env_file=None)
    assert _fragrance_advisor(off, discovery, FakeClock(NOW)) is None
    assert built == []  # no 10ML client while the flag is off
    clean_env.setenv("COOLHUNTER_FRAGRANCE_TOOLS_ENABLED", "true")
    on = Settings(_env_file=None)
    assert isinstance(
        _fragrance_advisor(on, discovery, FakeClock(NOW)), FragranceAdvisor
    )
    assert len(built) == 1


def test_the_shopper_container_resolves_the_fragrance_advisor(clean_env):
    from coolhunter_api.application.fragrance_advisor import FragranceAdvisor
    from coolhunter_api.container import ShopperContainer

    clean_env.setenv("COOLHUNTER_FRAGRANCE_TOOLS_ENABLED", "true")

    async def build():
        container = ShopperContainer()
        advisor = container.fragrance_advisor()
        for close in container.adapters.closers():
            await close()
        return advisor

    assert isinstance(asyncio.run(build()), FragranceAdvisor)


def _shopper_adapters(**settings):
    container = ShopperAdaptersContainer()
    container.settings.override(Settings(_env_file=None, **settings))
    return container


def test_the_garment_cutter_gets_the_thread_setting(clean_env):
    one = _shopper_adapters().garment_cutter()
    two = _shopper_adapters(garment_cutout_threads=2).garment_cutter()
    assert (one._mask._threads, two._mask._threads) == (1, 2)


def test_selfies_and_garments_share_one_photo_limit(clean_env):
    adapters = _shopper_adapters()
    assert adapters.face_analyser()._limit is adapters.garment_cutter()._limit
