"""An in-process, short-lived cache in front of the catalog.

Product details live here and nowhere else: never persisted, never logged. It is
the one place a card looks a product up, so a search and the cards it shows agree.
"""

from collections import OrderedDict
from collections.abc import Sequence
from datetime import datetime, timedelta

from coolhunter_api.application.ports import CatalogSearch, Clock
from coolhunter_api.domain.catalog import (
    CatalogFilters,
    CatalogPage,
    CatalogProduct,
    Gone,
    ProductRef,
)


class CachedCatalog:
    def __init__(
        self,
        inner: CatalogSearch,
        clock: Clock,
        ttl_seconds: int = 300,
        max_entries: int = 2000,
    ) -> None:
        self._inner = inner
        self._clock = clock
        self._ttl = timedelta(seconds=ttl_seconds)
        self._max = max_entries
        self._entries: OrderedDict[str, tuple[CatalogProduct, datetime]] = OrderedDict()

    def _put(self, product: CatalogProduct) -> None:
        self._entries[product.id] = (product, self._clock.now())
        self._entries.move_to_end(product.id)
        while len(self._entries) > self._max:
            self._entries.popitem(last=False)

    def _fresh(self, ref: ProductRef) -> CatalogProduct | None:
        entry = self._entries.get(ref.product_id)
        if entry is None:
            return None
        product, stored = entry
        if self._clock.now() - stored > self._ttl:
            del self._entries[ref.product_id]
            return None
        # a variant ref resolves only to a product that holds that variant
        if ref.variant_id is not None and all(
            v.id != ref.variant_id for v in product.variants
        ):
            return None
        self._entries.move_to_end(ref.product_id)
        return product

    async def search(
        self, query: str, filters: CatalogFilters, cursor: str | None = None
    ) -> CatalogPage:
        page = await self._inner.search(query, filters, cursor)
        for product in page.products:
            self._put(product)
        return page

    async def lookup(
        self, refs: Sequence[ProductRef], country: str
    ) -> tuple[CatalogProduct | Gone, ...]:
        found: list[CatalogProduct | Gone | None] = [self._fresh(r) for r in refs]
        missing = [r for r, hit in zip(refs, found, strict=True) if hit is None]
        if missing:
            fetched = iter(await self._inner.lookup(missing, country))
            for i, hit in enumerate(found):
                if hit is None:
                    result = next(fetched)
                    if isinstance(result, CatalogProduct):
                        self._put(result)
                    found[i] = result
        return tuple(hit for hit in found if hit is not None)
