"""Countries, as ISO 3166-1 alpha-2 codes."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

# (call) currencies used by one country only; EUR and the like are left out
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
