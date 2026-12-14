"""Turn an intent and a profile into a ranked handful of catalog products.

The profile's sizes and the season's palette only rank; the shopper's own words
(colour, gender, budget) filter. Nothing here logs a title, query or price.
"""

import re
from dataclasses import dataclass
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from coolhunter_api.application.ports import CatalogSearch, Intent
from coolhunter_api.domain.catalog import (
    CatalogFilters,
    CatalogProduct,
    CatalogVariant,
    ProductRef,
)
from coolhunter_api.domain.country import country_for_currency
from coolhunter_api.domain.palette_colours import SHOPIFY_COLOURS
from coolhunter_api.domain.profile import PALETTES, Profile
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


Found = Results | NoResults | NeedCountry | Busy


def _country(profile: Profile) -> str | None:
    if profile.country is not None:
        return profile.country.code
    if profile.budget is not None:
        return country_for_currency(profile.budget.currency)
    return None


def _max_price(intent: Intent, profile: Profile) -> tuple[Decimal | None, str | None]:
    profile_currency = None if profile.budget is None else profile.budget.currency
    stated = intent.facts.budget
    if stated is not None and stated.max_price is not None:
        return stated.max_price, stated.currency or profile_currency
    if profile.budget is not None and profile.budget.max_price is not None:
        return profile.budget.max_price, profile.budget.currency
    return None, None


def _palette_words(profile: Profile) -> tuple[str, ...]:
    if profile.colour is None:
        return ()
    names = PALETTES[profile.colour.season]
    return tuple(w for name in names for w in SHOPIFY_COLOURS.get(name, ()))


def _in_size(variant: CatalogVariant, sizes: set[str]) -> bool:
    return variant.options.get("Size", "").casefold() in sizes


def _on_palette(product: CatalogProduct, words: tuple[str, ...]) -> bool:
    texts = [product.title] + [v.options.get("Color", "") for v in product.variants]
    tokens = {t for text in texts for t in re.findall(r"[a-z]+", text.lower())}
    return any(w in tokens for w in words)


def _best_variant(product: CatalogProduct, sizes: set[str]) -> CatalogVariant | None:
    if not product.variants:
        return None
    return min(
        product.variants,
        key=lambda v: (not _in_size(v, sizes), not v.available),
    )


class FindProducts:
    def __init__(self, catalog: CatalogSearch) -> None:
        self._catalog = catalog

    async def __call__(
        self, intent: Intent, text: str, profile: Profile, last: LastSearch | None
    ) -> Found:
        ask = intent.search
        revising = intent.kind == "revise" and last is not None
        more = revising and ask.more
        if last is not None and more:
            # the cursor belongs to the filters it came with: send them as they were
            return await self._run(last.query, last.filters, last.cursor, profile)
        # a country the message states is this search's first choice; the Stylist
        # path, not this use case, saves it
        country = intent.facts.country or _country(profile)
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
            query = intent.query or text
            cursor = None
            sizes = colours = ()
            gender = None
        if ask.garment_class is not None:
            sizes = tuple(
                s.value for s in profile.sizes if s.garment_class == ask.garment_class
            )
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
        words = _palette_words(profile)

        def rank(product: CatalogProduct) -> tuple[bool, bool]:
            fits = any(_in_size(v, size_set) for v in product.variants)
            return (not fits, not _on_palette(product, words))

        shown = tuple(sorted(page.products, key=rank)[:SHOWN])
        items: list[ProductRef] = []
        for product in shown:
            best = _best_variant(product, size_set)
            items.append(
                ProductRef(
                    product_id=product.id,
                    variant_id=None if best is None else best.id,
                )
            )
        return Results(
            search=search,
            items=tuple(items),
            shown=shown,
            fresh_restart=fresh_restart,
        )
