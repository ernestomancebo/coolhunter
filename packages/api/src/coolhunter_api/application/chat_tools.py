"""The tools the chat agent may call, one ChatTools per turn.

Every result is a small frozen value that is safe to show a model: Listings are
named by id with title, price, currency and merchant. A link never appears here;
the renderer looks links up by id. Bad input and spent limits come back as a
Refusal, never as an exception, because the agent passes model-chosen values.

A search takes one of the turn's slots when it starts. A search refused for
quota gives its slot back; one that reached the search service and failed keeps
the slot and the reserved unit, since the service may have charged for it.
"""

import re
from collections import Counter
from collections.abc import Sequence
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from coolhunter_api.application.cache_keys import quota_period
from coolhunter_api.application.ports import (
    Clock,
    ConversationState,
    ConversationStore,
    QuotaStore,
)
from coolhunter_api.application.search_listings import SearchListings
from coolhunter_api.domain.conversation import (
    Budget,
    Correction,
    StoredGarment,
    StoredListing,
)
from coolhunter_api.domain.description import Description
from coolhunter_api.domain.listing import Listing
from coolhunter_api.domain.match import Match
from coolhunter_api.domain.price_bands import Band, in_band, price_bands
from coolhunter_api.platform.errors import SearchCapExhausted, SearchFailed

MAX_CORRECTION_CHARS = 120
CORRECTION_TOP = 3
_MAX_N = 10

_MODEL = ConfigDict(frozen=True, extra="forbid")


class ListingView(BaseModel):
    model_config = _MODEL

    id: str
    title: str
    price: Decimal | None
    currency: str | None
    merchant: str | None


class GarmentView(BaseModel):
    model_config = _MODEL

    id: int
    person_label: str
    class_name: str
    description: str | None
    status: str
    listings: tuple[ListingView, ...]


class ShowResultsResult(BaseModel):
    model_config = _MODEL

    garments: tuple[GarmentView, ...]


class BandView(BaseModel):
    model_config = _MODEL

    index: int
    label: Decimal
    currency: str
    low: Decimal
    high: Decimal


class BandsResult(BaseModel):
    model_config = _MODEL

    garment_id: int
    bands: tuple[BandView, ...]


class NarrowResult(BaseModel):
    model_config = _MODEL

    garment_id: int
    reason: str


class FilterResult(BaseModel):
    model_config = _MODEL

    garment_id: int
    listings: tuple[ListingView, ...]
    currency: str | None = None
    # True when nothing fit and the listings hold the nearest one instead
    nearest: bool


class SearchResult(BaseModel):
    model_config = _MODEL

    garment_id: int
    status: Literal["found", "not_found"]
    listings: tuple[ListingView, ...]


class Forgotten(BaseModel):
    model_config = _MODEL

    message: str = "Everything stored about this conversation was deleted."


class Refusal(BaseModel):
    model_config = _MODEL

    reason: Literal[
        "unknown_garment",
        "bad_input",
        "bad_budget",
        "too_many_searches",
        "quota",
        "search_failed",
    ]
    message: str


_URLISH = re.compile(r"://|^www\.|^[\w-]+(\.[\w-]+)+(/\S*)?$", re.IGNORECASE)


def _scrub(text: str | None) -> str | None:
    if text is None:
        return None
    words = [w for w in text.split() if not _URLISH.search(w.strip("()[]<>\"',;"))]
    return " ".join(words)


def _view(listing: StoredListing) -> ListingView:
    return ListingView(
        id=listing.id,
        title=_scrub(listing.title) or "",
        price=listing.price,
        currency=listing.currency,
        merchant=_scrub(listing.merchant),
    )


def matches_of(listings: Sequence[StoredListing]) -> tuple[Match, ...]:
    """The stored Listings as the Matches that price_bands and in_band read."""
    return tuple(
        Match(
            listing=Listing(
                title=x.title,
                price=x.price,
                currency=x.currency,
                merchant=x.merchant,
                thumbnail_url="",
                link="",
                position=x.rank,
            ),
            score=x.score if x.score is not None else 0.0,
            rank=x.rank,
        )
        for x in listings
    )


def _band_view(band: Band) -> BandView:
    return BandView(
        index=band.index,
        label=band.label,
        currency=band.currency,
        low=band.low,
        high=band.high,
    )


def _unknown(garment_id: int) -> Refusal:
    return Refusal(
        reason="unknown_garment",
        message=f"There is no garment {garment_id} in this conversation.",
    )


def _main_currency(rows: Sequence[StoredListing]) -> str | None:
    """The most common currency; a tie goes to the best-ranked priced listing's."""
    priced = sorted(
        (x for x in rows if x.price is not None and x.currency is not None),
        key=lambda x: x.rank,
    )
    if not priced:
        return None
    counts = Counter(str(x.currency).upper() for x in priced)
    top = max(counts.values())
    return next(
        c for c in (str(x.currency).upper() for x in priced) if counts[c] == top
    )


def _clamp(n: int) -> int:
    return min(max(n, 1), _MAX_N)


class ChatTools:
    def __init__(
        self,
        store: ConversationStore,
        conversation_key: str,
        search: SearchListings,
        quota: QuotaStore,
        clock: Clock,
        monthly_cap: int,
        max_searches: int = 2,
    ) -> None:
        self._store = store
        self._key = conversation_key
        self._search = search
        self._quota = quota
        self._clock = clock
        self._monthly_cap = monthly_cap
        self._max_searches = max_searches
        self._searches = 0
        self._claimed: dict[int, int] = {}
        self._banded: list[int] = []

    @property
    def banded(self) -> tuple[int, ...]:
        """The garments price_bands offered bands for this turn, first call first."""
        return tuple(self._banded)

    async def _garment(
        self, garment_id: int
    ) -> tuple[ConversationState, StoredGarment] | Refusal:
        state = await self._store.load(self._key)
        if state is None:
            return _unknown(garment_id)
        garment = next((g for g in state.garments if g.id == garment_id), None)
        if garment is None:
            return _unknown(garment_id)
        return state, garment

    @staticmethod
    def _listings(
        state: ConversationState, garment: StoredGarment
    ) -> list[StoredListing]:
        rows = [state.listings[i] for i in garment.listing_ids if i in state.listings]
        return sorted(rows, key=lambda x: x.rank)

    def _garment_view(
        self, state: ConversationState, garment: StoredGarment, n: int
    ) -> GarmentView:
        top = self._listings(state, garment)[:n]
        return GarmentView(
            id=garment.id,
            person_label=garment.person_label,
            class_name=garment.class_name,
            description=garment.description,
            status=garment.status,
            listings=tuple(_view(x) for x in top),
        )

    async def show_results(
        self, garment_ids: Sequence[int] | None = None, n: int = 3
    ) -> ShowResultsResult | Refusal:
        state = await self._store.load(self._key)
        if state is None:
            if garment_ids:
                return _unknown(garment_ids[0])
            return ShowResultsResult(garments=())
        garments = state.garments
        if garment_ids is not None:
            known = {g.id for g in garments}
            missing = [i for i in garment_ids if i not in known]
            if missing:
                return _unknown(missing[0])
            garments = tuple(g for g in garments if g.id in set(garment_ids))
        return ShowResultsResult(
            garments=tuple(self._garment_view(state, g, _clamp(n)) for g in garments)
        )

    async def price_bands(
        self, garment_id: int
    ) -> BandsResult | NarrowResult | Refusal:
        found = await self._garment(garment_id)
        if isinstance(found, Refusal):
            return found
        state, garment = found
        bands = price_bands(matches_of(self._listings(state, garment)))
        if bands is None:
            return NarrowResult(
                garment_id=garment_id,
                reason="the prices are too few or too close to split into bands",
            )
        if garment_id not in self._banded:
            self._banded.append(garment_id)
        return BandsResult(
            garment_id=garment_id, bands=tuple(_band_view(b) for b in bands)
        )

    async def filter_by_budget(
        self,
        garment_id: int,
        band_index: int | None = None,
        max_price: Decimal | None = None,
        n: int = 3,
    ) -> FilterResult | NarrowResult | Refusal:
        if (band_index is None) == (max_price is None):
            return Refusal(
                reason="bad_budget",
                message="Give exactly one of band_index or max_price.",
            )
        if max_price is not None and not (max_price.is_finite() and max_price > 0):
            return Refusal(
                reason="bad_budget", message="max_price must be a number above 0."
            )
        found = await self._garment(garment_id)
        if isinstance(found, Refusal):
            return found
        state, garment = found
        rows = self._listings(state, garment)
        by_rank = {x.rank: x for x in rows}
        n = _clamp(n)
        currency: str | None = None
        if band_index is not None:
            bands = price_bands(matches_of(rows))
            if bands is None:
                return NarrowResult(
                    garment_id=garment_id,
                    reason="the prices are too few or too close to split into bands",
                )
            band = next((b for b in bands if b.index == band_index), None)
            if band is None:
                return Refusal(
                    reason="bad_budget",
                    message=f"There is no band {band_index}; use 1 to {len(bands)}.",
                )
            chosen, inside = in_band(matches_of(rows), band, n)
            picked = [by_rank[m.rank] for m in chosen]
            currency = band.currency
            budget = Budget(garment_id=garment_id, band_index=band_index)
        else:
            assert max_price is not None
            currency = _main_currency(rows)
            priced = [
                (x, x.price)
                for x in rows
                if x.price is not None
                and x.currency is not None
                and x.currency.upper() == currency
            ]
            under = [x for x, price in priced if price <= max_price]
            inside = bool(under)
            if under:
                picked = under[:n]
            elif priced:
                picked = [min(priced, key=lambda p: p[1] - max_price)[0]]
            else:
                picked = []
            budget = Budget(garment_id=garment_id, max_price=max_price)
        await self._store.set_budget(self._key, budget, self._clock.now())
        return FilterResult(
            garment_id=garment_id,
            listings=tuple(_view(x) for x in picked),
            currency=currency,
            nearest=bool(picked) and not inside,
        )

    async def search_description(
        self, garment_id: int, text: str
    ) -> SearchResult | Refusal:
        words = re.sub(r"\s+", " ", text).strip()
        if not words or len(words) > MAX_CORRECTION_CHARS:
            return Refusal(
                reason="bad_input",
                message=(
                    f"Give a description of 1 to {MAX_CORRECTION_CHARS} characters."
                ),
            )
        found = await self._garment(garment_id)
        if isinstance(found, Refusal):
            return found
        # claim the slot and the correction number before any await, so parallel
        # tool calls cannot overspend the cap or reuse an id
        if self._searches >= self._max_searches:
            return Refusal(
                reason="too_many_searches",
                message="No more searches this turn; answer with what you have.",
            )
        self._searches += 1
        n = (
            max(
                self._next_correction(found[0], garment_id) - 1,
                self._claimed.get(garment_id, 0),
            )
            + 1
        )
        self._claimed[garment_id] = n
        description = Description(text=words)
        try:
            if not await self._search.is_cached(description):
                granted = await self._quota.reserve(
                    quota_period(self._clock.now()), 1, self._monthly_cap
                )
                if granted == 0:
                    self._searches -= 1  # refused for quota: the slot is given back
                    return Refusal(
                        reason="quota", message="The monthly search limit is reached."
                    )
            result = await self._search(description)
        except SearchCapExhausted:
            return Refusal(
                reason="quota", message="The monthly search limit is reached."
            )
        except SearchFailed:
            return Refusal(
                reason="search_failed", message="The search failed; try again later."
            )
        now = self._clock.now()
        ordered = sorted(result.listings, key=lambda x: x.position)
        rows = tuple(
            StoredListing(
                id=f"{garment_id}-c{n}-{rank}",
                title=x.title,
                price=x.price if x.price is not None and x.price > 0 else None,
                currency=x.currency,
                merchant=x.merchant,
                link=x.link,
                rank=rank,
                score=None,
            )
            for rank, x in enumerate(ordered, start=1)
        )
        status: Literal["found", "not_found"] = "found" if rows else "not_found"
        await self._store.save_listings(self._key, garment_id, rows, status, now)
        await self._store.add_correction(
            self._key, Correction(garment_id=garment_id, text=words, at=now)
        )
        return SearchResult(
            garment_id=garment_id,
            status=status,
            listings=tuple(_view(x) for x in rows[:CORRECTION_TOP]),
        )

    @staticmethod
    def _next_correction(state: ConversationState, garment_id: int) -> int:
        return 1 + sum(1 for c in state.corrections if c.garment_id == garment_id)

    async def forget_me(self) -> Forgotten:
        await self._store.forget(self._key)
        return Forgotten()
