"""Countries, as ISO 3166-1 alpha-2 codes."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from types import MappingProxyType

from coolhunter_api.domain.country_names import COUNTRY_NAMES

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


# other names a person may give a country they ship to, besides its short name
_ALIASES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "US": (
            "united states of america",
            "the united states",
            "usa",
            "u s",
            "u s a",
            "the us",
            "the states",
        ),
        "GB": (
            "uk",
            "u k",
            "britain",
            "great britain",
            "england",
            "scotland",
            "wales",
            "northern ireland",
        ),
        "IE": ("republic of ireland", "eire"),
        "TR": ("turkey", "turkiye"),
        "CZ": ("czech republic",),
        "CI": ("ivory coast", "cote d ivoire"),
        "CV": ("cabo verde",),
        "SZ": ("swaziland",),
        "TL": ("east timor",),
        "MK": ("macedonia",),
        "MM": ("burma",),
        "MO": ("macau",),
        "KR": ("korea", "republic of korea"),
        "KP": ("dprk",),
        "CG": ("republic of the congo", "congo brazzaville"),
        "CD": (
            "democratic republic of the congo",
            "dr congo",
            "drc",
            "congo kinshasa",
        ),
        "NL": ("holland", "the netherlands"),
        "AE": ("uae", "emirates"),
        "VA": ("holy see", "vatican"),
        "VN": ("viet nam",),
        "RU": ("russian federation",),
        "PS": ("palestinian territories",),
        "BS": ("the bahamas",),
        "GM": ("the gambia",),
        "FM": ("federated states of micronesia",),
    }
)
# a capitalised two-letter code counts after one of these, or as the whole answer
_CODE_CUE = re.compile(
    r"(?:\bcountry(?:\s+code)?\s*(?::|=|\bis\b)?|\bship(?:s|ping)?\s+(?:it\s+)?to"
    r"|\bdeliver(?:y|ed|s)?\s+(?:it\s+)?to)\s*$",
    re.IGNORECASE,
)


def _fold(text: str) -> str:
    """Lower case, accents and punctuation dropped, "&" as "and", one space apart:
    "Côte d’Ivoire" is "cote d ivoire", "U.S.A." is "u s a"."""
    stripped = "".join(
        c
        for c in unicodedata.normalize("NFKD", text.replace("&", " and "))
        if not unicodedata.combining(c)
    )
    return " ".join(re.sub(r"[^\w]+", " ", stripped.casefold()).split())


def _names() -> tuple[tuple[str, str], ...]:
    """(folded name, code), longest first, so a longer name wins its words."""
    named: dict[str, str] = {}
    for code, name in COUNTRY_NAMES.items():
        folded = _fold(name)
        named[folded] = code
        if folded.startswith("st "):
            named["saint " + folded[3:]] = code
        named["the " + folded] = code
    for code, aliases in _ALIASES.items():
        for alias in aliases:
            named[_fold(alias)] = code
    return tuple(sorted(named.items(), key=lambda pair: -len(pair[0])))


_BY_NAME = _names()


def countries_named(text: str) -> frozenset[str]:
    """The countries a piece of text names.

    By name, in any case and with or without accents, a longer name taking its
    words first ("Northern Ireland" is GB, "Dominican Republic" is not also
    Dominica). "America" only as the whole answer ("South America" is no
    country). By a two-letter code only in capitals, when it is a real code and
    the whole answer or follows "country:" or "ship to" ("NO idea" is no country).
    """
    folded = f" {_fold(text)} "
    found: set[str] = set()
    if folded.strip() == "america":
        return frozenset({"US"})
    for name, code in _BY_NAME:
        marked = f" {name} "
        if marked in folded:
            found.add(code)
            # the words are taken: a shorter name inside them is not read again
            folded = folded.replace(marked, " | ")
    whole = text.strip().strip(".!")
    if whole in COUNTRY_NAMES:
        found.add(whole)
    for match in re.finditer(r"\b([A-Z]{2})\b", text):
        code = match.group(1)
        if code in COUNTRY_NAMES and _CODE_CUE.search(text[: match.start()]):
            found.add(code)
    return frozenset(found)
