"""The catalog cache on a shared Redis, so every container sees one set of products.

Same behaviour as application.catalog_cache.CachedCatalog, minus the LRU: the
instance's maxmemory-policy and each key's expiry bound it. Product details live
here for the expiry only; a Redis failure reads as a miss or drops the write.
"""

from collections.abc import Sequence

import pydantic
from redis.asyncio import Redis

from coolhunter_api.application.ports import CatalogSearch
from coolhunter_api.domain.catalog import (
    CatalogFilters,
    CatalogPage,
    CatalogProduct,
    Gone,
    ProductRef,
)
from coolhunter_api.infrastructure.redis_stores import _FAILURES, _log_failure


class RedisCatalogCache:
    def __init__(
        self,
        inner: CatalogSearch,
        client: Redis,
        ttl_seconds: int = 300,
        prefix: str = "catalog:",
    ) -> None:
        self._inner = inner
        self._client = client
        self._ttl = ttl_seconds
        self._prefix = prefix

    def _key(self, country: str, product_id: str) -> str:
        return f"{self._prefix}{country}:{product_id}"

    async def _put_all(self, country: str, products: Sequence[CatalogProduct]) -> None:
        if not products:
            return
        try:
            async with self._client.pipeline(transaction=False) as pipe:
                for product in products:
                    pipe.set(
                        self._key(country, product.id),
                        product.model_dump_json(),
                        ex=self._ttl,
                    )
                await pipe.execute()
        except _FAILURES as error:
            _log_failure("catalog set", error)

    async def _read(
        self, refs: Sequence[ProductRef], country: str
    ) -> list[CatalogProduct | None]:
        keys = [self._key(country, r.product_id) for r in refs]
        try:
            raws = await self._client.mget(keys)
        except _FAILURES as error:
            _log_failure("catalog mget", error)
            return [None] * len(refs)
        return [self._parse(raw, ref) for raw, ref in zip(raws, refs, strict=True)]

    @staticmethod
    def _parse(raw: bytes | str | None, ref: ProductRef) -> CatalogProduct | None:
        if raw is None:
            return None
        try:
            product = CatalogProduct.model_validate_json(raw)
        except pydantic.ValidationError:
            return None
        if product.id != ref.product_id:
            return None
        # a variant ref resolves only to a product that holds that variant
        if ref.variant_id is not None and all(
            v.id != ref.variant_id for v in product.variants
        ):
            return None
        return product

    async def search(
        self, query: str, filters: CatalogFilters, cursor: str | None = None
    ) -> CatalogPage:
        page = await self._inner.search(query, filters, cursor)
        await self._put_all(filters.country, page.products)
        return page

    async def lookup(
        self, refs: Sequence[ProductRef], country: str
    ) -> tuple[CatalogProduct | Gone, ...]:
        if not refs:
            return ()
        found: list[CatalogProduct | Gone | None] = list(
            await self._read(refs, country)
        )
        missing = [r for r, hit in zip(refs, found, strict=True) if hit is None]
        if missing:
            fetched = iter(await self._inner.lookup(missing, country))
            fresh: list[CatalogProduct] = []
            for i, hit in enumerate(found):
                if hit is None:
                    # a short answer leaves the missing refs gone
                    result = next(fetched, None) or Gone(ref=refs[i])
                    if isinstance(result, CatalogProduct):
                        fresh.append(result)
                    found[i] = result
            await self._put_all(country, fresh)
        return tuple(hit for hit in found if hit is not None)
