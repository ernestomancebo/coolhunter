from collections.abc import Mapping, Sequence

from coolhunter_api.application.cache_keys import quota_period
from coolhunter_api.application.ports import Clock, QuotaStore
from coolhunter_api.application.search_listings import SearchListings
from coolhunter_api.domain.description import Description
from coolhunter_api.domain.garment import Garment
from coolhunter_api.platform.errors import SearchCapExhausted


class SearchBudget:
    def __init__(
        self,
        search: SearchListings,
        quota: QuotaStore,
        clock: Clock,
        monthly_cap: int,
    ) -> None:
        self._search = search
        self._quota = quota
        self._clock = clock
        self._monthly_cap = monthly_cap

    async def reserve(
        self, chosen: Sequence[Garment], descriptions: Mapping[str, Description]
    ) -> tuple[list[Garment], dict[str, str]]:
        """Reserve search quota for the cache misses; return what may be searched.

        Cache hits are always searchable. Misses are grouped by search key and
        each distinct key takes one unit, best score first; the garments of the
        keys the grant does not cover get a note. Raises SearchCapExhausted
        when there are misses and nothing could be reserved.
        """
        cached: set[str] = set()
        misses: dict[str, list[Garment]] = {}
        for garment in chosen:
            description = descriptions.get(garment.id)
            if description is None:
                continue
            key = self._search.key_for(description)
            if key in misses:
                misses[key].append(garment)
            elif await self._search.is_cached(description):
                cached.add(garment.id)
            else:
                misses[key] = [garment]
        # chosen is best-score first, so the first key to appear is the best one
        groups = list(misses.values())
        granted = 0
        if groups:
            granted = await self._quota.reserve(
                quota_period(self._clock.now()), len(groups), self._monthly_cap
            )
            if granted == 0:
                raise SearchCapExhausted("the monthly search cap is reached")
        notes = {
            g.id: f"garment {g.id} not searched: monthly search cap reached"
            for group in groups[granted:]
            for g in group
        }
        allowed = cached | {g.id for group in groups[:granted] for g in group}
        return [g for g in chosen if g.id in allowed], notes
