import inspect
from datetime import UTC, datetime

from coolhunter_api.application.catalog_cache import CachedCatalog
from coolhunter_api.application.ports import CatalogSearch
from coolhunter_api.domain.catalog import (
    CatalogFilters,
    CatalogPage,
    CatalogProduct,
    Gone,
    ProductRef,
)
from coolhunter_api.testing import FakeCatalog, FakeClock, catalog_product, sync

FILTERS = CatalogFilters(country="GB")


def _clock() -> FakeClock:
    return FakeClock(datetime(2026, 1, 1, tzinfo=UTC))


def _ref(product: CatalogProduct, variant: str | None = None) -> ProductRef:
    return ProductRef(product_id=product.id, variant_id=variant)


@sync
async def test_lookup_served_from_cache_after_search():
    p = catalog_product(1)
    inner = FakeCatalog(pages=[CatalogPage(products=(p,), cursor=None)])
    cache = CachedCatalog(inner, _clock())
    assert isinstance(cache, CatalogSearch)
    await cache.search("jacket", FILTERS)
    assert await cache.lookup([_ref(p)], "GB") == (p,)
    assert inner.lookups == []


@sync
async def test_entries_expire_after_five_minutes():
    p = catalog_product(1)
    clock = _clock()
    inner = FakeCatalog(
        pages=[CatalogPage(products=(p,), cursor=None)], known={p.id: p}
    )
    cache = CachedCatalog(inner, clock)
    await cache.search("jacket", FILTERS)
    clock.advance(301)
    assert await cache.lookup([_ref(p)], "GB") == (p,)
    assert len(inner.lookups) == 1


@sync
async def test_lru_drops_oldest_past_max():
    a, b, c = catalog_product(1), catalog_product(2), catalog_product(3)
    inner = FakeCatalog(
        pages=[CatalogPage(products=(a, b, c), cursor=None)],
        known={a.id: a, b.id: b, c.id: c},
    )
    cache = CachedCatalog(inner, _clock(), max_entries=2)
    await cache.search("jacket", FILTERS)
    await cache.lookup([_ref(b), _ref(c)], "GB")
    assert inner.lookups == []
    await cache.lookup([_ref(a)], "GB")
    assert inner.lookups == [(_ref(a),)]


@sync
async def test_gone_not_cached():
    ref = ProductRef(product_id="gid://shopify/p/test-9", variant_id=None)
    inner = FakeCatalog()
    cache = CachedCatalog(inner, _clock())
    assert await cache.lookup([ref], "GB") == (Gone(ref=ref),)
    await cache.lookup([ref], "GB")
    assert len(inner.lookups) == 2


@sync
async def test_variant_ref_misses_when_cached_product_lacks_variant():
    p = catalog_product(1, variants=("v1", "v2"))
    inner = FakeCatalog(
        pages=[CatalogPage(products=(p,), cursor=None)], known={p.id: p}
    )
    cache = CachedCatalog(inner, _clock())
    await cache.search("jacket", FILTERS)
    await cache.lookup([_ref(p, f"{p.id}-v2")], "GB")
    assert inner.lookups == []
    await cache.lookup([_ref(p, f"{p.id}-gone")], "GB")
    assert len(inner.lookups) == 1


@sync
async def test_lookup_keeps_ref_order_mixing_hits_and_misses():
    a, b, c = catalog_product(1), catalog_product(2), catalog_product(3)
    inner = FakeCatalog(
        pages=[CatalogPage(products=(b,), cursor=None)],
        known={a.id: a, c.id: c},
    )
    cache = CachedCatalog(inner, _clock())
    await cache.search("jacket", FILTERS)
    got = await cache.lookup([_ref(a), _ref(b), _ref(c)], "GB")
    assert got == (a, b, c)
    assert inner.lookups == [(_ref(a), _ref(c))]


def test_cache_never_persists():
    params = inspect.signature(CachedCatalog).parameters
    assert set(params) == {"inner", "clock", "ttl_seconds", "max_entries"}


@sync
async def test_cache_is_per_country():
    p = catalog_product(1)
    inner = FakeCatalog(
        pages=[CatalogPage(products=(p,), cursor=None)], known={p.id: p}
    )
    cache = CachedCatalog(inner, _clock())
    await cache.search("jacket", CatalogFilters(country="GB"))
    await cache.lookup([_ref(p)], "GB")
    assert inner.lookups == []
    await cache.lookup([_ref(p)], "US")
    assert len(inner.lookups) == 1
