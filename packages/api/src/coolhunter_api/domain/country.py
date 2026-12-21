"""Countries, as ISO 3166-1 alpha-2 codes."""

from __future__ import annotations

import re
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


# the names a person may give a country they ship to, by code; a country missing
# here is still accepted when its two-letter code is written
_NAMES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "US": ("united states", "united states of america", "usa", "america"),
        "CA": ("canada",),
        "GB": (
            "united kingdom",
            "uk",
            "britain",
            "great britain",
            "england",
            "scotland",
            "wales",
            "northern ireland",
        ),
        "IE": ("ireland",),
        "AU": ("australia",),
        "NZ": ("new zealand",),
        "JP": ("japan",),
        "CH": ("switzerland",),
        "SE": ("sweden",),
        "NO": ("norway",),
        "DK": ("denmark",),
        "FI": ("finland",),
        "IS": ("iceland",),
        "MX": ("mexico",),
        "BR": ("brazil",),
        "AR": ("argentina",),
        "CL": ("chile",),
        "CO": ("colombia",),
        "PE": ("peru",),
        "IN": ("india",),
        "SG": ("singapore",),
        "HK": ("hong kong",),
        "KR": ("south korea", "korea"),
        "CN": ("china",),
        "TW": ("taiwan",),
        "TH": ("thailand",),
        "MY": ("malaysia",),
        "ID": ("indonesia",),
        "PH": ("philippines",),
        "VN": ("vietnam",),
        "AE": ("united arab emirates", "uae"),
        "SA": ("saudi arabia",),
        "IL": ("israel",),
        "TR": ("turkey", "türkiye"),
        "ZA": ("south africa",),
        "NG": ("nigeria",),
        "KE": ("kenya",),
        "EG": ("egypt",),
        "MA": ("morocco",),
        "PL": ("poland",),
        "CZ": ("czechia", "czech republic"),
        "SK": ("slovakia",),
        "HU": ("hungary",),
        "RO": ("romania",),
        "FR": ("france",),
        "DE": ("germany",),
        "ES": ("spain",),
        "IT": ("italy",),
        "PT": ("portugal",),
        "NL": ("netherlands", "holland"),
        "BE": ("belgium",),
        "LU": ("luxembourg",),
        "AT": ("austria",),
        "GR": ("greece",),
        "EE": ("estonia",),
        "LV": ("latvia",),
        "LT": ("lithuania",),
        "SI": ("slovenia",),
        "HR": ("croatia",),
    }
)


def countries_named(text: str) -> frozenset[str]:
    """The countries a piece of text names: by name in any case, or by its
    two-letter code in capitals (so "in", "it" and "us" stay words)."""
    plain = " ".join(text.replace("’", "'").casefold().split())
    found: set[str] = set()
    for code, names in _NAMES.items():
        for name in names:
            if re.search(rf"(?<![\w']){re.escape(name)}(?![\w'])", plain):
                found.add(code)
                break
    for token in re.findall(r"\b[A-Z]{2}\b", text):
        found.add(token)
    return frozenset(found)
