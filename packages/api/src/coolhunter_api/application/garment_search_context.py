"""Resolve one garment request and the saved profile into the search to run.

What the current request states wins; a saved personal fact fills a gap only for
the shopper's own search. A search for someone else keeps the destination and the
currency but none of the shopper's size, shopping department or budget. Season
palettes only rank, so they are not resolved here. Nothing here logs a title,
query or price.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from coolhunter_api.domain.catalog import CatalogFilters, GarmentRequest
from coolhunter_api.domain.clothing_preferences import ShoppingDepartment
from coolhunter_api.domain.country import country_for_currency, usual_currency
from coolhunter_api.domain.garment_style_match import (
    GarmentRankContext,
    RankPreference,
    quiz_preference,
)
from coolhunter_api.domain.profile import Profile

Gender = Literal["Female", "Male", "Unisex"]

_DEPARTMENT_GENDER: dict[ShoppingDepartment, Gender | None] = {
    "mens": "Male",
    "womens": "Female",
    "unisex": "Unisex",
    "any": None,
}
_GENDER_DEPARTMENT: dict[str, ShoppingDepartment] = {
    "Male": "mens",
    "Female": "womens",
    "Unisex": "unisex",
}


class LastSearch(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    query: str
    filters: CatalogFilters
    cursor: str | None
    # what the search asked, so a continuation keeps its scope
    request: GarmentRequest | None = None
    # the normalized criteria it was ranked by, so a later page ranks the same way
    rank_context: GarmentRankContext | None = None


@dataclass(frozen=True)
class NeedCountry:
    pass


@dataclass(frozen=True)
class NeedQuery:
    """A find with nothing to search for: no query, garment or colour was read."""


@dataclass(frozen=True)
class NeedCurrency:
    """A price cap whose currency is stated nowhere: asking keeps its amount honest."""


@dataclass(frozen=True)
class ResolvedGarmentSearch:
    query: str
    filters: CatalogFilters
    request: GarmentRequest


def department_for_gender(gender: str | None) -> ShoppingDepartment | None:
    """The shopping department a catalog gender filter stands for."""
    return None if gender is None else _GENDER_DEPARTMENT.get(gender)


def profile_gender_filter(profile: Profile) -> Literal["Female", "Male"] | None:
    """The catalog department the profile shops in; non-binary or unset applies none."""
    if profile.gender is None:
        return None
    return {"female": "Female", "male": "Male"}.get(profile.gender.value)


def _saved_gender(profile: Profile) -> Gender | None:
    """A saved department beats the saved gender, even when it applies no filter."""
    department = profile.clothing_preferences.department
    if department is not None:
        return _DEPARTMENT_GENDER[department]
    return profile_gender_filter(profile)


def _country(request: GarmentRequest, profile: Profile, own: bool) -> str | None:
    """The country this search ships to: stated, saved, or read off a currency."""
    if request.country is not None:
        return request.country
    if profile.country is not None:
        return profile.country.code
    currencies = (
        profile.budget.currency if own and profile.budget else None,
        request.currency,
    )
    for currency in currencies:
        if currency is not None and (code := country_for_currency(currency)):
            return code
    return None


def _price(
    request: GarmentRequest,
    profile: Profile,
    own: bool,
    base: CatalogFilters | None,
) -> tuple[Decimal | None, str | None] | NeedCurrency:
    """The cap and the currency it is stated in; None when there is no cap."""
    budget = profile.budget if own else None
    if request.max_price is not None:
        # a display preference never reinterprets the amount
        currency = (
            request.currency
            or (base.currency if base else None)
            or (budget.currency if budget else None)
        )
        return NeedCurrency() if currency is None else (request.max_price, currency)
    if base is not None:
        return base.max_price, base.currency
    if budget is not None and budget.max_price is not None:
        return budget.max_price, budget.currency
    return None, None


def _display_currency(
    request: GarmentRequest,
    profile: Profile,
    own: bool,
    base: CatalogFilters | None,
    country: str,
) -> str | None:
    """Prices shown in: stated, the last search's, the saved currency, the budget's,
    else the destination's usual currency."""
    return (
        request.currency
        or (base.currency if base else None)
        or (profile.currency.code if profile.currency else None)
        or (profile.budget.currency if own and profile.budget else None)
        or usual_currency(country)
    )


def garment_rank_context(
    request: GarmentRequest, profile: Profile
) -> GarmentRankContext:
    """What this search ranks by: the shopper's confirmed taste for their own
    search; for someone else, nothing personal (the request's own exclusions
    still apply when scoring)."""
    if request.mode is not None:
        mode = request.mode
    elif request.scope == "self" and profile.match is not None:
        mode = profile.match.value
    else:
        mode = "style"
    if request.scope != "self":
        return GarmentRankContext(mode=mode)
    preferences = [
        RankPreference(
            category=choice.category,
            value=choice.value,
            polarity=choice.polarity,
            source="direct",
        )
        for choice in profile.clothing_preferences.choices
    ]
    style = profile.personal_style
    if style is not None:
        for option_ids, polarity in (
            (style.result.liked, "like"),
            (style.result.avoided, "avoid"),
        ):
            for option_id in option_ids:
                pref = quiz_preference(option_id, polarity)  # type: ignore[arg-type]
                if pref is not None:
                    preferences.append(pref)
    return GarmentRankContext(
        season=profile.colour.season if profile.colour else None,
        preferences=tuple(preferences),
        affinities=style.result.affinities if style is not None else (),
        mode=mode,
    )


def resolve_garment_search(
    request: GarmentRequest, profile: Profile, last: LastSearch | None
) -> ResolvedGarmentSearch | NeedCountry | NeedQuery | NeedCurrency:
    if last is not None and request.more:
        # the cursor belongs to the filters it came with: send them as they were
        # and so does the scope it was asked in
        kept = (last.request or request).model_copy(
            update={"description": last.query, "more": True}
        )
        return ResolvedGarmentSearch(last.query, last.filters, kept)

    described = request.description.strip()
    revising = last is not None and not described
    base = last.filters if last is not None and revising else None
    own = request.scope == "self"
    query = last.query if last is not None and revising else described
    if not query:
        return NeedQuery()

    if base is not None:
        # a revise searches where the last search did, unless it states a country
        country: str | None = request.country or base.country
    else:
        country = _country(request, profile, own)
    if country is None:
        return NeedCountry()

    price = _price(request, profile, own, base)
    if isinstance(price, NeedCurrency):
        return price
    max_price, currency = price
    if max_price is None:
        currency = _display_currency(request, profile, own, base, country)

    if request.sizes:
        sizes = request.sizes
    elif request.garment_class is not None:
        sizes = (
            tuple(
                s.value
                for s in profile.sizes
                if s.garment_class == request.garment_class
            )
            if own
            else ()
        )
    else:
        sizes = base.sizes if base else ()

    if request.colour is not None:
        colours: tuple[str, ...] = (request.colour,)
    else:
        colours = base.colours if base else ()

    if request.department is not None:
        gender = _DEPARTMENT_GENDER[request.department]
    elif base is not None:
        gender = base.gender
    else:
        gender = _saved_gender(profile) if own else None

    filters = CatalogFilters(
        country=country,
        max_price=max_price,
        currency=currency,
        sizes=sizes,
        colours=colours,
        gender=gender,
    )
    return ResolvedGarmentSearch(
        query, filters, request.model_copy(update={"description": query})
    )
