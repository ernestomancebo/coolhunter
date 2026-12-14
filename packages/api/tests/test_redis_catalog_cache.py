"""RedisCatalogCache and CachedCatalog against one set of behavioural cases."""

import asyncio
import functools
import json
from datetime import UTC, datetime
from decimal import Decimal

import fakeredis
import fakeredis.aioredis
import pytest
from coolhunter_api.application.catalog_cache import CachedCatalog
from coolhunter_api.application.ports import CatalogSearch
from coolhunter_api.domain.catalog import (
    CatalogFilters,
    CatalogPage,
    CatalogProduct,
    CatalogVariant,
    Gone,
    ProductRef,
)
from coolhunter_api.infrastructure.redis_catalog_cache import RedisCatalogCache
from coolhunter_api.testing import FakeCatalog, FakeClock

FILTERS = CatalogFilters(country="GB")


def sync(fn):
    """Like testing.sync, but hands pytest fixtures through to the test."""

    @functools.wraps(fn)
    def run(**fixtures):
        asyncio.run(fn(**fixtures))

    return run


def _product(n: int, variants: tuple[str, ...] = ("v1",)) -> CatalogProduct:
    pid = f"gid://shopify/p/test-{n}"
    return CatalogProduct(
        id=pid,
        title=f"Test jacket {n}",
        image_url=None,
        variants=tuple(
            CatalogVariant(
                id=f"{pid}-{v}",
                title="M",
                price=Decimal(10),
                currency="GBP",
                available=True,
                seller="Test shop",
                url="https://example.test/p",
                options={"Size": "M"},
            )
            for v in variants
        ),
    )


def _ref(product: CatalogProduct, variant: str | None = None) -> ProductRef:
    return ProductRef(product_id=product.id, variant_id=variant)


def _redis_cache(inner, client=None, **kw):
    client = client or fakeredis.aioredis.FakeRedis()
    return RedisCatalogCache(inner, client, **kw)


def _memory_cache(inner):
    return CachedCatalog(inner, FakeClock(datetime(2026, 1, 1, tzinfo=UTC)))


@pytest.fixture(params=["memory", "redis"])
def make_cache(request):
    return _memory_cache if request.param == "memory" else _redis_cache


# -- behaviour both caches share --


@sync
async def test_lookup_served_from_cache_after_search(make_cache):
    p = _product(1)
    inner = FakeCatalog(pages=[CatalogPage(products=(p,), cursor=None)])
    cache = make_cache(inner)
    assert isinstance(cache, CatalogSearch)
    await cache.search("jacket", FILTERS)
    assert await cache.lookup([_ref(p)], "GB") == (p,)
    assert inner.lookups == []


@sync
async def test_cache_is_per_country(make_cache):
    p = _product(1)
    inner = FakeCatalog(
        pages=[CatalogPage(products=(p,), cursor=None)], known={p.id: p}
    )
    cache = make_cache(inner)
    await cache.search("jacket", CatalogFilters(country="GB"))
    await cache.lookup([_ref(p)], "GB")
    assert inner.lookups == []
    await cache.lookup([_ref(p)], "US")
    assert len(inner.lookups) == 1


@sync
async def test_gone_not_cached(make_cache):
    ref = ProductRef(product_id="gid://shopify/p/test-9", variant_id=None)
    inner = FakeCatalog()
    cache = make_cache(inner)
    assert await cache.lookup([ref], "GB") == (Gone(ref=ref),)
    await cache.lookup([ref], "GB")
    assert len(inner.lookups) == 2


@sync
async def test_variant_ref_misses_when_cached_product_lacks_variant(make_cache):
    p = _product(1, variants=("v1", "v2"))
    inner = FakeCatalog(
        pages=[CatalogPage(products=(p,), cursor=None)], known={p.id: p}
    )
    cache = make_cache(inner)
    await cache.search("jacket", FILTERS)
    await cache.lookup([_ref(p, f"{p.id}-v2")], "GB")
    assert inner.lookups == []
    await cache.lookup([_ref(p, f"{p.id}-gone")], "GB")
    assert len(inner.lookups) == 1


@sync
async def test_lookup_keeps_ref_order_mixing_hits_and_misses(make_cache):
    a, b, c = _product(1), _product(2), _product(3)
    inner = FakeCatalog(
        pages=[CatalogPage(products=(b,), cursor=None)],
        known={a.id: a, c.id: c},
    )
    cache = make_cache(inner)
    await cache.search("jacket", FILTERS)
    got = await cache.lookup([_ref(a), _ref(b), _ref(c)], "GB")
    assert got == (a, b, c)
    assert inner.lookups == [(_ref(a), _ref(c))]


@sync
async def test_looked_up_products_are_cached_for_the_next_lookup(make_cache):
    p = _product(1)
    inner = FakeCatalog(known={p.id: p})
    cache = make_cache(inner)
    await cache.lookup([_ref(p)], "GB")
    await cache.lookup([_ref(p)], "GB")
    assert len(inner.lookups) == 1


@sync
async def test_short_inner_answer_leaves_missing_refs_gone(make_cache):
    a, b = _product(1), _product(2)

    class Short:
        async def search(self, query, filters, cursor=None):
            raise AssertionError

        async def lookup(self, refs, country):
            return (a,)

    cache = make_cache(Short())
    assert await cache.lookup([_ref(a), _ref(b)], "GB") == (a, Gone(ref=_ref(b)))


@sync
async def test_product_is_cached_under_its_own_id_only(make_cache):
    a, b = _product(1), _product(2)
    inner = FakeCatalog(known={a.id: b})  # the inner answers a's ref with b
    cache = make_cache(inner)
    await cache.lookup([_ref(a)], "GB")
    await cache.lookup([_ref(a)], "GB")
    assert len(inner.lookups) == 2  # a's ref never hits b's entry
    assert await cache.lookup([_ref(b)], "GB") == (b,)
    assert len(inner.lookups) == 2


# -- Redis only --


@sync
async def test_every_write_carries_the_expiry():
    client = fakeredis.aioredis.FakeRedis()
    a, b = _product(1), _product(2)
    inner = FakeCatalog(
        pages=[CatalogPage(products=(a,), cursor=None)], known={b.id: b}
    )
    cache = _redis_cache(inner, client)
    await cache.search("jacket", FILTERS)
    await cache.lookup([_ref(b)], "GB")
    keys = [k async for k in client.scan_iter("catalog:*")]
    assert len(keys) == 2
    for key in keys:
        assert 0 < await client.ttl(key) <= 300


@sync
async def test_key_is_prefix_country_product_id():
    client = fakeredis.aioredis.FakeRedis()
    p = _product(1)
    inner = FakeCatalog(pages=[CatalogPage(products=(p,), cursor=None)])
    await _redis_cache(inner, client).search("jacket", FILTERS)
    assert await client.exists(f"catalog:GB:{p.id}") == 1


@sync
async def test_redis_down_reads_as_miss():
    server = fakeredis.FakeServer()
    server.connected = False
    client = fakeredis.aioredis.FakeRedis(server=server)
    p = _product(1)
    inner = FakeCatalog(
        pages=[CatalogPage(products=(p,), cursor=None)], known={p.id: p}
    )
    cache = _redis_cache(inner, client)
    page = await cache.search("jacket", FILTERS)
    assert page.products == (p,)
    assert await cache.lookup([_ref(p)], "GB") == (p,)
    assert len(inner.lookups) == 1


@sync
async def test_failures_log_only_the_exception_type(caplog):
    server = fakeredis.FakeServer()
    server.connected = False
    p = _product(1)
    inner = FakeCatalog(known={p.id: p})
    cache = _redis_cache(inner, fakeredis.aioredis.FakeRedis(server=server))
    await cache.lookup([_ref(p)], "GB")
    assert "ConnectionError" in caplog.text
    assert p.id not in caplog.text


@sync
async def test_unparseable_value_is_a_miss():
    client = fakeredis.aioredis.FakeRedis()
    p = _product(1)
    await client.set(f"catalog:GB:{p.id}", b"{not json")
    inner = FakeCatalog(known={p.id: p})
    cache = _redis_cache(inner, client)
    assert await cache.lookup([_ref(p)], "GB") == (p,)
    assert len(inner.lookups) == 1


@sync
async def test_value_for_another_product_is_a_miss():
    client = fakeredis.aioredis.FakeRedis()
    a, b = _product(1), _product(2)
    await client.set(f"catalog:GB:{a.id}", b.model_dump_json())
    inner = FakeCatalog(known={a.id: a})
    assert await _redis_cache(inner, client).lookup([_ref(a)], "GB") == (a,)
    assert len(inner.lookups) == 1


@sync
async def test_values_hold_no_user_data():
    client = fakeredis.aioredis.FakeRedis()
    p = _product(1)
    inner = FakeCatalog(pages=[CatalogPage(products=(p,), cursor=None)])
    await _redis_cache(inner, client).search("secret query", FILTERS)
    raw = await client.get(f"catalog:GB:{p.id}")
    assert set(json.loads(raw)) == set(CatalogProduct.model_fields)
    assert b"secret query" not in raw


@sync
async def test_lookup_of_no_refs_makes_no_call():
    inner = FakeCatalog()
    assert await _redis_cache(inner).lookup([], "GB") == ()
    assert inner.lookups == []
