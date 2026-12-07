import asyncio
import json
from collections.abc import Sequence

from coolhunter_api.application.cache_keys import embedding_key
from coolhunter_api.application.ports import (
    Cache,
    CropStore,
    Embedder,
    Refiner,
    ThumbnailFetcher,
    Vector,
)
from coolhunter_api.domain.garment import Garment
from coolhunter_api.domain.listing import Listing
from coolhunter_api.domain.match import Match
from coolhunter_api.platform.errors import CropExpired, ThumbnailRejected

_FETCHES_AT_ONCE = 8


class RefineListings:
    def __init__(
        self,
        fetcher: ThumbnailFetcher,
        embedders: Sequence[Embedder],
        refiner: Refiner,
        cache: Cache,
        crops: CropStore,
        top_n: int,
        ttl_seconds: int,
        fetch_deadline_seconds: float = 30,
    ) -> None:
        self._fetcher = fetcher
        self._embedders = tuple(embedders)
        self._refiner = refiner
        self._cache = cache
        self._crops = crops
        self._top_n = top_n
        self._ttl_seconds = ttl_seconds
        self._fetch_deadline_seconds = fetch_deadline_seconds

    @property
    def top_n(self) -> int:
        return self._top_n

    async def __call__(
        self, garment: Garment, listings: Sequence[Listing]
    ) -> tuple[Match, ...]:
        """The best `top_n` matches."""
        return (await self.ranked(garment, listings))[: self._top_n]

    async def ranked(
        self, garment: Garment, listings: Sequence[Listing]
    ) -> tuple[Match, ...]:
        """Every scored listing, best first."""
        crop = (
            await self._crops.get(garment.crop_ref)
            if garment.crop_ref is not None
            else None
        )
        if crop is None:
            raise CropExpired("the garment crop is no longer held")
        crop_vectors: dict[str, Vector] = {}
        for embedder in self._embedders:
            crop_vectors[embedder.name] = (await embedder.embed([crop]))[0]

        # vectors[url][embedder name]; a url missing here was rejected
        vectors: dict[str, dict[str, Vector]] = {}
        missing: dict[str, list[Embedder]] = {}
        for url in dict.fromkeys(item.thumbnail_url for item in listings):
            found: dict[str, Vector] = {}
            for embedder in self._embedders:
                key = embedding_key(url, embedder.name, embedder.revision)
                cached = await self._cache.get(key)
                if cached is None:
                    missing.setdefault(url, []).append(embedder)
                else:
                    found[embedder.name] = tuple(json.loads(cached))
            vectors[url] = found

        images = await self._fetch_all(list(missing))
        for url in missing:
            if url not in images:  # rejected, or not fetched before the deadline
                del vectors[url]
        for embedder in self._embedders:
            urls = [url for url in images if embedder in missing[url]]
            if not urls:
                continue
            embedded = await embedder.embed([images[url] for url in urls])
            for url, vector in zip(urls, embedded, strict=True):
                vectors[url][embedder.name] = vector
                key = embedding_key(url, embedder.name, embedder.revision)
                await self._cache.set(key, json.dumps(list(vector)), self._ttl_seconds)

        candidates = [
            (item, vectors[item.thumbnail_url])
            for item in listings
            if item.thumbnail_url in vectors
        ]
        if not candidates:
            return ()
        return await self._refiner.rank(crop_vectors, candidates, len(candidates))

    async def _fetch_all(self, urls: list[str]) -> dict[str, bytes]:
        """Fetch thumbnails eight at a time within the deadline, in `urls` order.

        A rejected thumbnail is left out; so is one still in flight when the deadline
        passes (cancelled), and the garment goes on with what arrived.
        """
        fetched: dict[str, bytes] = {}
        gate = asyncio.Semaphore(_FETCHES_AT_ONCE)

        async def one(url: str) -> None:
            async with gate:
                try:
                    fetched[url] = await self._fetcher.fetch(url)
                except ThumbnailRejected:
                    pass

        tasks = [asyncio.ensure_future(one(url)) for url in urls]
        try:
            async with asyncio.timeout(self._fetch_deadline_seconds) as deadline:
                await asyncio.gather(*tasks)
        except TimeoutError:
            if not deadline.expired():
                raise
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        return {url: fetched[url] for url in urls if url in fetched}
