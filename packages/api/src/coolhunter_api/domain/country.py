"""Countries, as ISO 3166-1 alpha-2 codes."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

# currencies used by one country only; EUR and the like are left out
_BY_CURRENCY: Mapping[str, str] = MappingProxyType(
    {
        "USD": "US",
        "GBP": "GB",
        "CAD": "CA",
        "AUD": "AU",
        "NZD": "NZ",
        "JPY": "JP",
        "CHF": "CH",
        "SEK": "SE",
        "NOK": "NO",
        "DKK": "DK",
        "MXN": "MX",
        "BRL": "BR",
        "INR": "IN",
        "SGD": "SG",
        "HKD": "HK",
        "KRW": "KR",
        "PLN": "PL",
        "CZK": "CZ",
        "ZAR": "ZA",
    }
)


def country_for_currency(currency: str) -> str | None:
    """The country a single-country currency belongs to; None for EUR or unknown."""
    return _BY_CURRENCY.get(currency)


_BY_COUNTRY: Mapping[str, str] = MappingProxyType(
    {country: currency for currency, country in _BY_CURRENCY.items()}
)


def usual_currency(country: str) -> str | None:
    """The currency a single-country currency's country usually prices in; None
    for the euro area and countries the registry does not know."""
    return _BY_COUNTRY.get(country)
