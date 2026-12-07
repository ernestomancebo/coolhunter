from collections.abc import Sequence

from pydantic import TypeAdapter, ValidationError

from coolhunter_api.application.cache_keys import quota_period, search_key
from coolhunter_api.application.ports import Cache, Clock, QuotaStore, ShoppingSearch
from coolhunter_api.domain.description import Description
from coolhunter_api.domain.garment import Garment
from coolhunter_api.domain.listing import Listing, Search
from coolhunter_api.platform.errors import SearchCapExhausted

_LISTINGS = TypeAdapter(tuple[Listing, ...])


def pick_for_search(
    garments: Sequence[Garment], limit: int
) -> tuple[tuple[Garment, ...], tuple[Garment, ...]]:
    """Split garments into (chosen, skipped): best score first, then id.

    Garments without a crop, and duplicates (the same person already has that
    garment), are skipped and use no slot.
    """
    ordered = sorted(garments, key=lambda g: (-g.score, g.id))
    searchable = [
        g
        for g in ordered
        if g.crop_ref is not None and g.association.status != "duplicate"
    ]
    chosen = tuple(searchable[: max(limit, 0)])
    taken = {g.id for g in chosen}
    skipped = tuple(g for g in ordered if g.id not in taken)
    return chosen, skipped


def shorter_query(text: str) -> str | None:
    """The category and colour of a `<category>, <colour>, <fit>, <material>` description.

    None when there are fewer than three comma parts: nothing to drop.
    """
    parts = [part.strip() for part in text.split(",")]
    parts = [part for part in parts if part]
    if len(parts) < 3:
        return None
    return ", ".join(parts[:2])


class SearchListings:
    def __init__(
        self,
        search: ShoppingSearch,
        cache: Cache,
        gl: str,
        hl: str,
        ttl_seconds: int,
        *,
        quota: QuotaStore | None = None,
        clock: Clock | None = None,
        monthly_cap: int = 0,
    ) -> None:
        self._search = search
        self._cache = cache
        self._gl = gl
        self._hl = hl
        self._ttl_seconds = ttl_seconds
        self._quota = quota
        self._clock = clock
        self._monthly_cap = monthly_cap

    def key_for(self, description: Description) -> str:
        return search_key(description, self._gl, self._hl, self._search.engine)

    async def cached(self, description: Description) -> Search | None:
        payload = await self._cache.get(self.key_for(description))
        if payload is None:
            return None
        try:
            listings = _LISTINGS.validate_json(payload)
        except ValidationError, ValueError:
            return None  # a corrupt or stale entry reads as a miss and is overwritten
        return self._search_of(description, listings)

    async def is_cached(self, description: Description) -> bool:
        return await self.cached(description) is not None

    async def __call__(self, description: Description) -> Search:
        hit = await self.cached(description)
        shorter = self._shorter(description)
        if hit is not None and (hit.listings or shorter is None):
            return hit
        if hit is None:
            hit = await self._fetch(description)
        if hit.listings or shorter is None:
            return hit
        # nothing for the full description: try its category and colour once
        retry = await self.cached(shorter)
        if retry is None:
            await self._spend_one()
            retry = await self._fetch(shorter)
        return self._search_of(description, retry.listings)

    def _shorter(self, description: Description) -> Description | None:
        if self._quota is None or self._clock is None:
            return None
        query = shorter_query(description.text)
        return None if query is None else Description(text=query)

    async def _spend_one(self) -> None:
        if self._quota is None or self._clock is None:
            raise RuntimeError("retry without a quota store")
        granted = await self._quota.reserve(
            quota_period(self._clock.now()), 1, self._monthly_cap
        )
        if granted == 0:
            raise SearchCapExhausted("the monthly search cap is reached")

    async def _fetch(self, description: Description) -> Search:
        listings = await self._search.search(description.text, self._gl, self._hl)
        payload = _LISTINGS.dump_json(listings).decode()
        await self._cache.set(self.key_for(description), payload, self._ttl_seconds)
        return self._search_of(description, listings)

    def _search_of(
        self, description: Description, listings: tuple[Listing, ...]
    ) -> Search:
        return Search(
            description=description,
            gl=self._gl,
            hl=self._hl,
            engine=self._search.engine,
            listings=listings,
        )
