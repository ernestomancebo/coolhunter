import pytest
from coolhunter_api.domain.country import country_for_currency


@pytest.mark.parametrize(
    ("currency", "country"),
    [("GBP", "GB"), ("USD", "US"), ("ZAR", "ZA"), ("EUR", None), ("XYZ", None)],
)
def test_country_for_currency(currency, country):
    assert country_for_currency(currency) == country


# --- recognising a country by name, for checking a stated country


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("the U.S.", "US"),
        ("U.S.A.", "US"),
        ("USA", "US"),
        ("the United States of America", "US"),
        ("America", "US"),
        ("México", "MX"),
        ("Mexico", "MX"),
        ("Dominican Republic", "DO"),
        ("Dominica", "DM"),
        ("Russia", "RU"),
        ("Ecuador", "EC"),
        ("Venezuela", "VE"),
        ("Türkiye", "TR"),
        ("Turkey", "TR"),
        ("Czech Republic", "CZ"),
        ("Czechia", "CZ"),
        ("Côte d'Ivoire", "CI"),
        ("Ivory Coast", "CI"),
        ("the UK", "GB"),
        ("Great Britain", "GB"),
        ("England", "GB"),
        ("Scotland", "GB"),
        ("Wales", "GB"),
        ("Northern Ireland", "GB"),
        ("Ireland", "IE"),
        ("Republic of Ireland", "IE"),
        ("Canada", "CA"),
        ("CA", "CA"),
        ("ship to CA", "CA"),
        ("country: CA", "CA"),
        ("Antigua and Barbuda", "AG"),
        ("Saint Lucia", "LC"),
        ("St. Lucia", "LC"),
        ("Papua New Guinea", "PG"),
        ("Guinea", "GN"),
        ("Niger", "NE"),
        ("Nigeria", "NG"),
        ("South Sudan", "SS"),
        ("Hong Kong", "HK"),
        ("Burma", "MM"),
        ("Antarctica", "AQ"),
    ],
)
def test_a_country_name_resolves_to_its_one_code(text, code):
    from coolhunter_api.domain.country import countries_named

    assert countries_named(text) == {code}


@pytest.mark.parametrize(
    ("text", "codes"),
    [
        ("South America", set()),
        ("I love America and Canada", {"CA"}),
        ("NO idea, Canada", {"CA"}),
        ("Russia", {"RU"}),
        ("in CA", set()),
        ("ship it to us", set()),
        ("it is in my bag", set()),
        ("ZZ", set()),
    ],
)
def test_loose_text_names_no_extra_country(text, codes):
    from coolhunter_api.domain.country import countries_named

    assert countries_named(text) == codes


def test_every_iso_country_is_known_by_name():
    from coolhunter_api.domain.country import countries_named
    from coolhunter_api.domain.country_names import COUNTRY_NAMES

    assert len(COUNTRY_NAMES) == 249
    for code, name in COUNTRY_NAMES.items():
        assert code in countries_named(name), (code, name)
