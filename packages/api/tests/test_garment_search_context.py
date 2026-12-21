from datetime import UTC, datetime
from decimal import Decimal

from coolhunter_api.application.garment_search_context import (
    LastSearch,
    NeedCountry,
    NeedCurrency,
    NeedQuery,
    ResolvedGarmentSearch,
    resolve_garment_search,
)
from coolhunter_api.domain.catalog import CatalogFilters, GarmentRequest
from coolhunter_api.domain.clothing_preferences import ClothingPreferences
from coolhunter_api.domain.country import usual_currency
from coolhunter_api.domain.profile import (
    BudgetPreference,
    CountryFact,
    CurrencyFact,
    GenderFact,
    Profile,
    SizeFact,
)

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _profile(
    country="CA",
    currency=None,
    gender=None,
    department=None,
    sizes=(),
    budget=None,
):
    return Profile(
        country=None
        if country is None
        else CountryFact(code=country, confirmed_at=NOW),
        currency=None
        if currency is None
        else CurrencyFact(code=currency, confirmed_at=NOW),
        gender=None if gender is None else GenderFact(value=gender, confirmed_at=NOW),
        clothing_preferences=ClothingPreferences(
            department=department,
            department_confirmed_at=None if department is None else NOW,
        ),
        sizes=tuple(
            SizeFact(garment_class=c, value=v, confirmed_at=NOW) for c, v in sizes
        ),
        budget=budget,
    )


def _budget(price, currency):
    return BudgetPreference(
        kind="max_price", max_price=Decimal(price), currency=currency, confirmed_at=NOW
    )


def _resolve(profile, last=None, **request):
    request.setdefault("description", "jacket")
    return resolve_garment_search(GarmentRequest(**request), profile, last)


def test_usual_currency_reuses_the_single_country_registry():
    assert usual_currency("CA") == "CAD"
    assert usual_currency("US") == "USD"
    assert usual_currency("DE") is None


def test_request_defaults():
    request = GarmentRequest(description="jacket")
    assert request.scope == "self"
    assert request.sizes == () and request.exclusions == ()
    assert request.more is False and request.verified_exclusions is False


def test_no_country_needs_one():
    assert _resolve(Profile()) == NeedCountry()
    assert _resolve(Profile(), description="  ") == NeedQuery()


def test_eur_budget_without_country_needs_destination():
    assert _resolve(Profile(), currency="EUR", max_price=Decimal(80)) == NeedCountry()


def test_country_read_off_a_single_country_currency():
    found = _resolve(Profile(), currency="GBP", max_price=Decimal(80))
    assert (found.filters.country, found.filters.currency) == ("GB", "GBP")


def test_default_currency_follows_the_country():
    assert _resolve(_profile("CA")).filters.currency == "CAD"
    assert _resolve(_profile("US")).filters.currency == "USD"


def test_currency_without_a_price_cap_is_kept():
    found = _resolve(_profile("CA", currency="USD"))
    assert (found.filters.currency, found.filters.max_price) == ("USD", None)


def test_euro_country_with_no_known_currency_sends_none():
    assert _resolve(_profile("DE")).filters.currency is None


def test_explicit_foreign_currency_wins_over_the_default():
    found = _resolve(_profile("CA"), currency="USD")
    assert found.filters.currency == "USD"


def test_price_cap_in_its_own_currency():
    found = _resolve(
        _profile("CA", currency="USD"), max_price=Decimal(80), currency="GBP"
    )
    assert (found.filters.max_price, found.filters.currency) == (Decimal(80), "GBP")


def test_bare_price_cap_uses_the_budget_currency():
    found = _resolve(_profile("CA", budget=_budget(500, "CAD")), max_price=Decimal(80))
    assert (found.filters.max_price, found.filters.currency) == (Decimal(80), "CAD")


def test_bare_price_cap_is_not_read_in_the_display_currency():
    assert (
        _resolve(_profile("CA", currency="USD"), max_price=Decimal(80))
        == NeedCurrency()
    )


def test_saved_budget_applies_to_a_self_search():
    found = _resolve(_profile("CA", budget=_budget(500, "CAD")))
    assert (found.filters.max_price, found.filters.currency) == (Decimal(500), "CAD")


def test_request_overrides_saved_size_and_colour():
    profile = _profile("CA", sizes=(("outer", "M"),))
    saved = _resolve(profile, garment_class="outer")
    assert saved.filters.sizes == ("M",)
    stated = _resolve(profile, garment_class="outer", sizes=("L",), colour="red")
    assert stated.filters.sizes == ("L",)
    assert stated.filters.colours == ("red",)


def test_saved_gender_maps_to_a_department():
    assert _resolve(_profile(gender="male")).filters.gender == "Male"
    assert _resolve(_profile(gender="female")).filters.gender == "Female"
    assert _resolve(_profile(gender="non-binary")).filters.gender is None


def test_saved_department_beats_saved_gender():
    profile = _profile(gender="male", department="womens")
    assert _resolve(profile).filters.gender == "Female"


def test_request_department_beats_saved_department():
    profile = _profile(gender="male", department="womens")
    assert _resolve(profile, department="mens").filters.gender == "Male"
    assert _resolve(profile, department="unisex").filters.gender == "Unisex"


def test_any_department_suppresses_saved_gender():
    assert _resolve(_profile(gender="male"), department="any").filters.gender is None
    saved_any = _profile(gender="male", department="any")
    assert _resolve(saved_any).filters.gender is None


def test_a_gift_suppresses_the_shoppers_own_defaults():
    profile = _profile(
        "CA",
        gender="male",
        department="mens",
        sizes=(("outer", "M"),),
        budget=_budget(100, "CAD"),
    )
    found = _resolve(profile, garment_class="outer", scope="other", country="GB")
    assert found.filters.country == "GB"
    assert found.filters.sizes == ()
    assert found.filters.gender is None
    assert found.filters.max_price is None
    assert found.request.scope == "other"


def test_a_gift_keeps_a_stated_department_and_size():
    profile = _profile("CA", gender="male", department="mens")
    found = _resolve(
        profile,
        department="unisex",
        scope="other",
        country="GB",
        sizes=("S",),
        garment_class="outer",
    )
    assert (found.filters.gender, found.filters.sizes) == ("Unisex", ("S",))


def test_a_gift_keeps_destination_currency():
    found = _resolve(_profile("CA", currency="USD"), scope="other", country="GB")
    assert found.filters.currency == "USD"
    found = _resolve(_profile("CA"), scope="other", country="GB", currency="GBP")
    assert found.filters.currency == "GBP"


def _last(cursor="next", **filters):
    filters.setdefault("country", "GB")
    return LastSearch(
        query="red coat", filters=CatalogFilters(**filters), cursor=cursor
    )


def test_more_keeps_the_recorded_query_and_filters():
    last = _last(colours=("red",), gender="Female")
    found = _resolve(_profile("CA"), last, description="", more=True)
    assert isinstance(found, ResolvedGarmentSearch)
    assert found.query == "red coat" and found.filters == last.filters


def test_refinement_keeps_the_last_search_and_overrides_what_it_states():
    last = _last(colours=("red",), gender="Female", sizes=("M",))
    found = _resolve(_profile("CA"), last, description="", colour="blue")
    assert found.query == "red coat"
    assert found.filters.colours == ("blue",)
    assert found.filters.gender == "Female"
    assert found.filters.country == "GB"
    assert found.request.description == "red coat"


def test_refinement_price_without_currency_uses_the_last_currency():
    last = _last(max_price=Decimal(90), currency="GBP")
    found = _resolve(_profile("CA"), last, description="", max_price=Decimal(50))
    assert (found.filters.max_price, found.filters.currency) == (Decimal(50), "GBP")


def test_a_described_search_after_another_starts_fresh():
    last = _last(colours=("red",))
    found = _resolve(_profile("CA"), last, description="scarf")
    assert found.query == "scarf" and found.filters.colours == ()
    assert found.filters.country == "CA"
