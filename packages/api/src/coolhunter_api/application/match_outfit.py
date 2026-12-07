import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence

from coolhunter_api.application.describe_garment import DescribeGarment
from coolhunter_api.application.describe_people import DescribePeople
from coolhunter_api.application.find_garments import FindGarments, Found
from coolhunter_api.application.garment_notes import failure_notes, skip_notes
from coolhunter_api.application.refine_listings import RefineListings
from coolhunter_api.application.search_budget import SearchBudget
from coolhunter_api.application.search_listings import SearchListings, pick_for_search
from coolhunter_api.domain.description import Description
from coolhunter_api.domain.garment import Garment
from coolhunter_api.domain.match import (
    GarmentResult,
    Match,
    MatchReport,
    PersonResult,
    Versions,
)
from coolhunter_api.domain.photo import Photo


class MatchOutfit:
    def __init__(
        self,
        find: FindGarments,
        describe: DescribeGarment,
        search: SearchListings,
        refine: RefineListings,
        budget: SearchBudget,
        max_garments: int,
        max_concurrency: int,
        versions: Versions,
        describe_people: DescribePeople | None = None,
    ) -> None:
        self._find = find
        self._describe = describe
        self._search = search
        self._refine = refine
        self._budget = budget
        self._max_garments = max_garments
        self._max_concurrency = max_concurrency
        self._versions = versions
        self._describe_people = describe_people

    async def __call__(self, photo: Photo) -> MatchReport:
        found = await self._find(photo)
        garments = gather_garments(found)
        chosen, skipped = pick_for_search(garments, self._max_garments)
        gate = asyncio.Semaphore(self._max_concurrency)
        notes = skip_notes(skipped, self._max_garments)

        async def guarded[T](
            owners: Sequence[Garment], work: Callable[[], Awaitable[T]]
        ) -> T | None:
            async with gate:
                try:
                    return await work()
                except Exception as error:  # noqa: BLE001
                    notes.update(failure_notes(owners, error))
                    return None

        descriptions: dict[str, Description] = {}
        to_describe: Sequence[Garment] = chosen
        if self._describe_people is not None:
            people = await self._describe_people(photo, found.outfits, chosen, gate)
            descriptions.update(people.descriptions)
            to_describe = people.fallback
        described = await asyncio.gather(
            *(guarded([g], lambda g=g: self._describe(g)) for g in to_describe)
        )
        descriptions.update(
            (g.id, d)
            for g, d in zip(to_describe, described, strict=True)
            if d is not None
        )

        searched, reserve_notes = await self._budget.reserve(chosen, descriptions)
        notes.update(reserve_notes)

        by_key = group_by_search_key(searched, descriptions, self._search)
        keys = list(by_key)
        searches = await asyncio.gather(
            *(
                guarded(
                    by_key[key],
                    lambda d=descriptions[by_key[key][0].id]: self._search(d),
                )
                for key in keys
            )
        )
        pairs = [
            (garment, search)
            for key, search in zip(keys, searches, strict=True)
            if search is not None
            for garment in by_key[key]
        ]
        search_keys = {
            garment.id: key
            for key, search in zip(keys, searches, strict=True)
            if search is not None
            for garment in by_key[key]
        }
        refined = await asyncio.gather(
            *(
                guarded([g], lambda g=g, s=s: self._refine.ranked(g, s.listings))
                for g, s in pairs
            )
        )
        ranked = {
            g.id: m for (g, _), m in zip(pairs, refined, strict=True) if m is not None
        }

        return assemble_report(
            found,
            garments,
            descriptions,
            ranked,
            search_keys,
            self._refine.top_n,
            notes,
            self._versions,
        )


def gather_garments(found: Found) -> list[Garment]:
    """Every garment of a finding: the outfits' in order, then the unassigned."""
    garments = [g for outfit in found.outfits for g in outfit.garments]
    garments.extend(found.unassigned)
    return garments


def group_by_search_key(
    searched: Sequence[Garment],
    descriptions: Mapping[str, Description],
    search: SearchListings,
) -> dict[str, list[Garment]]:
    """One search per distinct description; every garment of the key shares it."""
    by_key: dict[str, list[Garment]] = {}
    for garment in searched:
        key = search.key_for(descriptions[garment.id])
        by_key.setdefault(key, []).append(garment)
    return by_key


def assemble_report(
    found: Found,
    garments: Sequence[Garment],
    descriptions: Mapping[str, Description],
    ranked: Mapping[str, tuple[Match, ...]],
    search_keys: Mapping[str, str],
    top_n: int,
    notes: Mapping[str, str],
    versions: Versions,
) -> MatchReport:
    """The report: per person and unassigned; notes follow the finding's order.

    `ranked` holds every scored listing per garment; `matches` is its first `top_n`.
    """

    def result(garment: Garment) -> GarmentResult:
        every = ranked.get(garment.id, ())
        return GarmentResult(
            garment=garment,
            description=descriptions.get(garment.id),
            matches=every[:top_n],
            ranked=every,
            search_key=search_keys.get(garment.id),
        )

    people = tuple(
        PersonResult(
            person=outfit.person,
            garments=tuple(result(g) for g in outfit.garments),
        )
        for outfit in found.outfits
    )
    unassigned = tuple(result(g) for g in found.unassigned)
    ordered_notes = [
        *found.notes,
        *(notes[g.id] for g in garments if g.id in notes),
    ]
    return MatchReport(
        people=people,
        unassigned=unassigned,
        notes=tuple(ordered_notes),
        versions=versions,
    )
