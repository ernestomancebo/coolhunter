import pytest
from coolhunter_api.domain.country import country_for_currency


@pytest.mark.parametrize(
    ("currency", "country"),
    [("GBP", "GB"), ("USD", "US"), ("ZAR", "ZA"), ("EUR", None), ("XYZ", None)],
)
def test_country_for_currency(currency, country):
    assert country_for_currency(currency) == country
