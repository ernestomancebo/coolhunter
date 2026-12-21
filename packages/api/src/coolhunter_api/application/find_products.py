"""Turn an intent and a profile into ranked catalog products.

The profile's sizes and the season's palette only rank; the shopper's own words
(colour, gender, budget, a size for the garment) filter. Within the requested
colour, size and palette order, confirmed style evidence ranks comparable
candidates (domain/garment_style_match); a verified absolute exclusion removes
one. Every ranked unique ref of the page is kept, up to the provider page size.
Nothing here logs a title, query or price.
"""

import re
from dataclasses import dataclass
from typing import Any

from pydantic import JsonValue, ValidationError

from coolhunter_api.application.garment_search_context import (
    LastSearch,
    NeedCountry,
    NeedCurrency,
    NeedQuery,
    ResolvedGarmentSearch,
    department_for_gender,
    garment_rank_context,
    profile_gender_filter,
    resolve_garment_search,
)
from coolhunter_api.application.ports import CatalogSearch, Intent
from coolhunter_api.domain.catalog import (
    CatalogFilters,
    CatalogPage,
    CatalogProduct,
    CatalogVariant,
    GarmentRequest,
    ProductRef,
)
from coolhunter_api.domain.garment_style_match import (
    PALETTE_REASON,
    GarmentRankContext,
    StyleMatch,
    garment_evidence,
    query_terms,
    score_garment,
)
from coolhunter_api.domain.palette_match import (
    PaletteFit,
    matches_requested_colour,
    palette_fit,
)
from coolhunter_api.domain.profile import Profile, Season
from coolhunter_api.platform.errors import CatalogBusy, UpstreamError

__all__ = [
    "MAX_CANDIDATES",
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
    "read_search",
    "search_record",
]

# the most refs one page keeps: the catalog adapter's page size
MAX_CANDIDATES = 24
# further pages a chat search reads when every candidate on a page was excluded
EXCLUDED_PAGE_RETRIES = 2


@dataclass(frozen=True)
class Results:
    search: LastSearch
    # every ranked unique candidate, best first
    items: tuple[ProductRef, ...]
    # the product of each item, in the same order: what the budget check counts
    shown: tuple[CatalogProduct, ...]
    fresh_restart: bool
    # one per item, in the same order
    reasons: tuple[StyleMatch, ...] = ()


@dataclass(frozen=True)
class NoResults:
    search: LastSearch
    # every candidate read conflicted with an exclusion and the catalog has more:
    # "none of these matched", not "nothing exists"
    excluded_only: bool = False
    # the cursor given had expired: this is the first page again
    fresh_restart: bool = False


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
        continuing = last is not None and request.more
        if continuing and last is not None and last.rank_context is not None:
            context = last.rank_context
        else:
            context = garment_rank_context(resolved.request, profile)
        query = resolved.query
        if not continuing:
            terms = query_terms(query, context, resolved.request)
            if terms:
                query = " ".join((*terms, query))
        cursor = last.cursor if continuing and last is not None else None
        return await self._run(
            query, resolved.filters, cursor, resolved.request, context
        )

    async def page(self, search: LastSearch, cursor: str | None) -> Found:
        """Another page of a recorded search, ranked by its recorded criteria.

        One provider call: a page whose every candidate was excluded is returned
        empty with its cursor, never read past, and the caller pages on. When the
        cursor has expired, the restarted first page is returned as it is
        (fresh_restart): its caller shows it as the search's new start, so at
        most two provider calls answer a stale cursor.
        """
        request = search.request or GarmentRequest(description=search.query)
        context = search.rank_context or GarmentRankContext(
            mode=request.mode or "style"
        )
        return await self._run(
            search.query,
            search.filters,
            cursor,
            request,
            context,
            read_past_excluded=False,
        )

    async def _run(
        self,
        query: str,
        filters: CatalogFilters,
        cursor: str | None,
        request: GarmentRequest,
        context: GarmentRankContext,
        *,
        read_past_excluded: bool = True,
    ) -> Found:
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

        size_set = {s.casefold() for s in filters.sizes}
        # the context of a search for someone else carries no season
        season = context.season
        candidates, excluded = _candidates(
            page, size_set, season, filters, request, context
        )
        retries = 0
        # a page whose every candidate was ruled out says nothing about the next:
        # a chat search reads on, a bounded number of times
        while (
            read_past_excluded
            and not candidates
            and excluded
            and page.cursor
            and retries < EXCLUDED_PAGE_RETRIES
        ):
            retries += 1
            try:
                following = await self._catalog.search(query, filters, page.cursor)
            except CatalogBusy, UpstreamError:
                break
            page = following
            candidates, excluded = _candidates(
                page, size_set, season, filters, request, context
            )

        search = LastSearch(
            query=query,
            filters=filters,
            cursor=page.cursor,
            request=request,
            rank_context=context,
        )
        if not candidates:
            return NoResults(
                search=search,
                excluded_only=excluded and page.cursor is not None,
                fresh_restart=fresh_restart,
            )

        def product_rank(
            entry: tuple[CatalogProduct, CatalogVariant | None, StyleMatch],
        ) -> tuple[bool, bool, PaletteFit, float]:
            product, best, match = entry
            requested, size, _available, fit = _rank(
                product, best, size_set, season, filters.colours
            )
            # an exact search keeps provider relevance among comparable candidates
            style = 0.0 if context.mode == "exact" else -match.score
            return requested, size, fit, style

        # sorted is stable: provider order breaks every tie
        ranked = sorted(candidates, key=product_rank)[:MAX_CANDIDATES]
        reasons = tuple(
            _with_palette(match, product, best, season)
            for product, best, match in ranked
        )
        return Results(
            search=search,
            items=tuple(
                ProductRef(product_id=product.id, variant_id=best.id if best else None)
                for product, best, _ in ranked
            ),
            shown=tuple(product for product, _, _ in ranked),
            fresh_restart=fresh_restart,
            reasons=reasons,
        )


Candidate = tuple[CatalogProduct, CatalogVariant | None, StyleMatch]


def _candidates(
    page: CatalogPage,
    sizes: set[str],
    season: Season | None,
    filters: CatalogFilters,
    request: GarmentRequest,
    context: GarmentRankContext,
) -> tuple[list[Candidate], bool]:
    """The page's unique products, each with its best acceptable variant, and
    whether any product was dropped because every variant conflicts."""
    seen: set[str] = set()
    kept: list[Candidate] = []
    excluded = False
    for product in page.products:
        if product.id in seen:
            continue
        seen.add(product.id)
        options: list[tuple[CatalogVariant | None, StyleMatch]] = [
            (
                variant,
                score_garment(garment_evidence(product, variant), context, request),
            )
            for variant in (product.variants or (None,))
        ]
        acceptable = [(v, m) for v, m in options if not m.excluded]
        if not acceptable:
            excluded = True
            continue
        # the best variant among those no exclusion rules out
        best, match = min(
            acceptable,
            key=lambda pair: _rank(product, pair[0], sizes, season, filters.colours),
        )
        kept.append((product, best, match))
    return kept, excluded


def _with_palette(
    match: StyleMatch,
    product: CatalogProduct,
    variant: CatalogVariant | None,
    season: Season | None,
) -> StyleMatch:
    """The palette reason only when the shown shade verifiably suits the season."""
    colour = _variant_colour(variant)
    if (
        palette_fit(colour or product.title, season, title=not colour)
        != PaletteFit.MATCH
    ):
        return match
    return StyleMatch(
        score=match.score,
        reasons=(PALETTE_REASON, *match.reasons),
        unverified=match.unverified,
        excluded=match.excluded,
    )


def _match_record(match: StyleMatch) -> dict[str, JsonValue]:
    """A candidate's reason labels and its unverified characteristics: no score."""
    return {"reasons": list(match.reasons), "unverified": list(match.unverified)}


def search_record(
    found: Results | NoResults, search_id: str, title: str
) -> dict[str, JsonValue]:
    """A search as its data-products part holds it: the durable reference to it.

    Only our references to the catalog (ids, never a title, price, shop or URL),
    one match per item, the query and filters it ran with, the provider's cursor,
    the typed request and the normalized rank criteria (never the profile itself).
    """
    search = found.search
    items = found.items if isinstance(found, Results) else ()
    reasons = found.reasons if isinstance(found, Results) else ()
    if len(reasons) != len(items):
        reasons = tuple(StyleMatch(0.0, (), (), False) for _ in items)
    return {
        "search_id": search_id,
        "search_title": title,
        "query": search.query,
        "filters": search.filters.model_dump(mode="json"),
        "cursor": search.cursor,
        "items": [
            {"product_id": ref.product_id, "variant_id": ref.variant_id}
            for ref in items
        ],
        "matches": [_match_record(match) for match in reasons],
        "request": (
            None if search.request is None else search.request.model_dump(mode="json")
        ),
        "rank_context": (
            None
            if search.rank_context is None
            else search.rank_context.model_dump(mode="json")
        ),
    }


def read_search(data: Any) -> LastSearch | None:
    """The search a data-products part's data records; None when it does not read.

    The request and rank context are read when the part holds them, each on its
    own: one that no longer reads drops alone. A part stored before they were
    kept still loads, without them.
    """
    if not isinstance(data, dict):
        return None
    fields = {k: data.get(k) for k in ("query", "filters", "cursor")}
    try:
        search = LastSearch.model_validate(fields)
    except ValidationError:
        return None
    for key in ("request", "rank_context"):
        if data.get(key) is None:
            continue
        try:
            search = LastSearch.model_validate({**search.model_dump(), key: data[key]})
        except ValidationError:
            pass
    return search
