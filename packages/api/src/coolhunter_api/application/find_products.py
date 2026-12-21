"""Turn an intent and a profile into a ranked handful of catalog products.

The profile's sizes and the season's palette only rank; the shopper's own words
(colour, gender, budget, a size for the garment) filter. Nothing here logs a
title, query or price.
"""

import re
from dataclasses import dataclass

from coolhunter_api.application.garment_search_context import (
    LastSearch,
    NeedCountry,
    NeedCurrency,
    NeedQuery,
    ResolvedGarmentSearch,
    department_for_gender,
    profile_gender_filter,
    resolve_garment_search,
)
from coolhunter_api.application.ports import CatalogSearch, Intent
from coolhunter_api.domain.catalog import (
    CatalogFilters,
    CatalogProduct,
    CatalogVariant,
    GarmentRequest,
    ProductRef,
)
from coolhunter_api.domain.palette_match import (
    PaletteFit,
    matches_requested_colour,
    palette_fit,
)
from coolhunter_api.domain.profile import Profile, Season
from coolhunter_api.platform.errors import CatalogBusy, UpstreamError

__all__ = [
    "SHOWN",
    "Busy",
    "Exhausted",
    "FindProducts",
    "Found",
    "LastSearch",
    "NeedCountry",
    "NeedCurrency",
    "NeedQuery",
    "NoResults",
    "Results",
    "garment_words",
    "profile_gender_filter",
]

SHOWN = 6


@dataclass(frozen=True)
class Results:
    search: LastSearch
    items: tuple[ProductRef, ...]
    shown: tuple[CatalogProduct, ...]
    fresh_restart: bool


@dataclass(frozen=True)
class NoResults:
    search: LastSearch


@dataclass(frozen=True)
class Busy:
    pass


@dataclass(frozen=True)
class Exhausted:
    """ "More" after the last page: nothing is left to fetch."""

    search: LastSearch


Found = Results | NoResults | NeedCountry | Busy | Exhausted | NeedQuery | NeedCurrency


# the words a garment class is searched by when the Router read no query
_CLASS_WORDS = {
    "bag": "bag",
    "belt": "belt",
    "footwear": "shoes",
    "outer": "coat",
    "dress": "dress",
    "sunglasses": "sunglasses",
    "pants": "trousers",
    "top": "top",
    "shorts": "shorts",
    "skirt": "skirt",
    "headwear": "hat",
    "scarf/tie": "scarf",
}
_ARTICLE = re.compile(r"^(?:the|a|an|my|some)\s+", re.IGNORECASE)


def garment_words(colour: str | None, garment: str, garment_class: str | None) -> str:
    """A colour and a garment, in words; a class names the garment when none is given."""
    if not garment and garment_class is not None:
        garment = _CLASS_WORDS.get(garment_class, "")
    return " ".join(w for w in (colour or "", garment) if w)


def _query(intent: Intent) -> str | None:
    """The Router's query, else its colour and garment reading; never the raw message."""
    if intent.query:
        return intent.query
    ask = intent.search
    garment = next((_ARTICLE.sub("", g).strip() for g in intent.garments), "")
    return garment_words(ask.colour, garment, ask.garment_class) or None


def _in_size(variant: CatalogVariant, sizes: set[str]) -> bool:
    return variant.options.get("Size", "").casefold() in sizes


def _variant_colour(variant: CatalogVariant | None) -> str:
    if variant is None:
        return ""
    return next(
        (
            value.strip()
            for name, value in variant.options.items()
            if name.casefold() in {"color", "colour"} and value.strip()
        ),
        "",
    )


def _rank(
    product: CatalogProduct,
    variant: CatalogVariant | None,
    sizes: set[str],
    season: Season | None,
    requested: tuple[str, ...],
) -> tuple[bool, bool, bool, PaletteFit]:
    colour = _variant_colour(variant)
    text = colour or product.title
    return (
        not matches_requested_colour(text, requested, title=not colour),
        not (variant is not None and _in_size(variant, sizes)),
        not (variant is not None and variant.available),
        palette_fit(text, season, title=not colour),
    )


def _best_variant(
    product: CatalogProduct,
    sizes: set[str],
    season: Season | None,
    requested: tuple[str, ...],
) -> CatalogVariant | None:
    return min(
        product.variants,
        key=lambda variant: _rank(product, variant, sizes, season, requested),
        default=None,
    )


def _request(intent: Intent, query: str, revising: bool) -> GarmentRequest:
    """The typed reading of an Intent's search: what the message itself states."""
    ask, facts = intent.search, intent.facts
    budget = facts.budget
    sizes = (
        tuple(s.value for s in facts.sizes if s.garment_class == ask.garment_class)
        if ask.garment_class is not None
        else ()
    )
    return GarmentRequest(
        description=query,
        garment_class=ask.garment_class,
        colour=ask.colour,
        department=department_for_gender(ask.gender),
        sizes=sizes,
        country=facts.country,
        currency=(budget.currency if budget is not None else None) or facts.currency,
        max_price=None if budget is None else budget.max_price,
        mode=facts.match,
        more=revising and ask.more,
    )


class FindProducts:
    def __init__(self, catalog: CatalogSearch) -> None:
        self._catalog = catalog

    async def __call__(
        self, ask: Intent | GarmentRequest, profile: Profile, last: LastSearch | None
    ) -> Found:
        """Search for an Intent's reading of a message, or for a typed request."""
        if isinstance(ask, GarmentRequest):
            return await self.search(ask, profile, last)
        revising = ask.kind == "revise" and last is not None
        # a revise states only what it changes: the last search's words stay
        query = "" if revising else _query(ask)
        if not revising and query is None:
            return NeedQuery()
        return await self.search(_request(ask, query or "", revising), profile, last)

    async def search(
        self, request: GarmentRequest, profile: Profile, last: LastSearch | None
    ) -> Found:
        if last is not None and request.more and last.cursor is None:
            # the last page was shown: asking again would start over at page 1
            return Exhausted(search=last)
        resolved = resolve_garment_search(request, profile, last)
        if not isinstance(resolved, ResolvedGarmentSearch):
            return resolved
        cursor = last.cursor if last is not None and request.more else None
        return await self._run(
            resolved.query, resolved.filters, cursor, profile, resolved.request
        )

    async def _run(
        self,
        query: str,
        filters: CatalogFilters,
        cursor: str | None,
        profile: Profile,
        request: GarmentRequest,
    ) -> Found:
        sizes = filters.sizes
        fresh_restart = False
        try:
            try:
                page = await self._catalog.search(query, filters, cursor)
            except UpstreamError:
                if cursor is None:
                    raise
                fresh_restart = True
                page = await self._catalog.search(query, filters, None)
        except CatalogBusy:
            return Busy()

        search = LastSearch(
            query=query, filters=filters, cursor=page.cursor, request=request
        )
        if not page.products:
            return NoResults(search=search)

        size_set = {s.casefold() for s in sizes}
        # the shopper's own palette never ranks a search for someone else
        own = request.scope == "self"
        season = profile.colour.season if own and profile.colour else None
        candidates = [
            (product, _best_variant(product, size_set, season, filters.colours))
            for product in page.products
        ]

        def product_rank(pair: tuple[CatalogProduct, CatalogVariant | None]):
            requested, size, _available, fit = _rank(
                pair[0], pair[1], size_set, season, filters.colours
            )
            return requested, size, fit

        ranked = sorted(candidates, key=product_rank)[:SHOWN]
        shown = tuple(product for product, _ in ranked)
        items = [
            ProductRef(product_id=product.id, variant_id=best.id if best else None)
            for product, best in ranked
        ]
        return Results(
            search=search,
            items=tuple(items),
            shown=shown,
            fresh_restart=fresh_restart,
        )
