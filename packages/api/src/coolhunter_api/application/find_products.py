"""Turn an intent and a profile into a ranked handful of catalog products.

The profile's sizes and the season's palette only rank; the shopper's own words
(colour, gender, budget, a size for the garment) filter. Nothing here logs a
title, query or price.
"""

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from coolhunter_api.application.ports import CatalogSearch, Intent
from coolhunter_api.domain.catalog import (
    CatalogFilters,
    CatalogProduct,
    CatalogVariant,
    ProductRef,
)
from coolhunter_api.domain.country import country_for_currency
from coolhunter_api.domain.palette_match import (
    PaletteFit,
    matches_requested_colour,
    palette_fit,
)
from coolhunter_api.domain.profile import Profile, Season
from coolhunter_api.platform.errors import CatalogBusy, UpstreamError

SHOWN = 6


class LastSearch(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    query: str
    filters: CatalogFilters
    cursor: str | None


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
class NeedCountry:
    pass


@dataclass(frozen=True)
class Busy:
    pass


@dataclass(frozen=True)
class Exhausted:
    """ "More" after the last page: nothing is left to fetch."""

    search: LastSearch


@dataclass(frozen=True)
class NeedQuery:
    """A find with nothing to search for: no query, garment or colour was read."""


Found = Results | NoResults | NeedCountry | Busy | Exhausted | NeedQuery


def _country(intent: Intent, profile: Profile) -> str | None:
    """The country this search ships to: stated, saved, or read off a currency."""
    if intent.facts.country is not None:
        return intent.facts.country
    if profile.country is not None:
        return profile.country.code
    currencies = (
        None if profile.budget is None else profile.budget.currency,
        None if intent.facts.budget is None else intent.facts.budget.currency,
    )
    for currency in currencies:
        if currency is not None and (code := country_for_currency(currency)):
            return code
    return None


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


def _query(intent: Intent) -> str | None:
    """The Router's query, else its colour and garment reading; never the raw message."""
    if intent.query:
        return intent.query
    ask = intent.search
    garment = next((_ARTICLE.sub("", g).strip() for g in intent.garments), "")
    if not garment and ask.garment_class is not None:
        garment = _CLASS_WORDS.get(ask.garment_class, "")
    words = " ".join(w for w in (ask.colour or "", garment) if w)
    return words or None


def _sizes(intent: Intent, profile: Profile, garment_class: str) -> tuple[str, ...]:
    """A size the message states for the class wins over the profile's, as budget does."""
    stated = tuple(
        s.value for s in intent.facts.sizes if s.garment_class == garment_class
    )
    if stated:
        return stated
    return tuple(s.value for s in profile.sizes if s.garment_class == garment_class)


def _max_price(intent: Intent, profile: Profile) -> tuple[Decimal | None, str | None]:
    profile_currency = None if profile.budget is None else profile.budget.currency
    stated = intent.facts.budget
    if stated is not None and stated.max_price is not None:
        return stated.max_price, stated.currency or profile_currency
    if profile.budget is not None and profile.budget.max_price is not None:
        return profile.budget.max_price, profile.budget.currency
    return None, None


def profile_gender_filter(profile: Profile) -> Literal["Female", "Male"] | None:
    """The catalog department the profile shops in; non-binary or unset applies none."""
    if profile.gender is None:
        return None
    return {"female": "Female", "male": "Male"}.get(profile.gender.value)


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


class FindProducts:
    def __init__(self, catalog: CatalogSearch) -> None:
        self._catalog = catalog

    async def __call__(
        self, intent: Intent, profile: Profile, last: LastSearch | None
    ) -> Found:
        ask = intent.search
        revising = intent.kind == "revise" and last is not None
        more = revising and ask.more
        if last is not None and more:
            if last.cursor is None:
                # the last page was shown: asking again would start over at page 1
                return Exhausted(search=last)
            # the cursor belongs to the filters it came with: send them as they were
            return await self._run(last.query, last.filters, last.cursor, profile)

        if last is not None and revising:
            # a revise searches where the last search did, unless it states a country
            country: str | None = intent.facts.country or last.filters.country
        else:
            query = _query(intent)
            if query is None:
                return NeedQuery()
            # a country the message states is this search's first choice; the
            # Stylist path, not this use case, saves it
            country = _country(intent, profile)
        if country is None:
            return NeedCountry()
        max_price, currency = _max_price(intent, profile)

        if last is not None and revising:
            query = last.query
            base = last.filters
            cursor = None
            stated_price = intent.facts.budget
            if stated_price is None or stated_price.max_price is None:
                max_price, currency = base.max_price, base.currency
            elif stated_price.currency is None:
                currency = base.currency or currency
            sizes = base.sizes
            colours = base.colours
            gender = base.gender
        else:
            cursor = None
            sizes = colours = ()
            # the profile's gender stands in only when the message states none
            gender = profile_gender_filter(profile)
        if ask.garment_class is not None:
            sizes = _sizes(intent, profile, ask.garment_class)
        if ask.colour is not None:
            colours = (ask.colour,)
        if ask.gender is not None:
            gender = ask.gender

        filters = CatalogFilters(
            country=country,
            max_price=max_price,
            currency=currency if max_price is not None else None,
            sizes=sizes,
            colours=colours,
            gender=gender,
        )
        return await self._run(query, filters, cursor, profile)

    async def _run(
        self, query: str, filters: CatalogFilters, cursor: str | None, profile: Profile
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

        search = LastSearch(query=query, filters=filters, cursor=page.cursor)
        if not page.products:
            return NoResults(search=search)

        size_set = {s.casefold() for s in sizes}
        season = profile.colour.season if profile.colour else None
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
