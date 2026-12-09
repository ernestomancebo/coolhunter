"""Which currency a message names, read with plain rules (no model).

A budget stated without a currency waits until the user names one, so these
rules decide what counts as naming it:

- an ISO 4217 code: the common ones (USD, CAD, EUR, GBP, MXN, ...) in any case;
  any other code in capitals, or as the whole message, so "top" or "try" in a
  sentence stay words;
- a currency word: "US dollars", "canadian dollars", "euros", "pounds",
  "mexican pesos", "yen", ...;
- a sign: "€", "£", "¥", or a dollar with its country ("US$", "C$", "A$", "MX$").

A bare "$", "dollars", "bucks" or "pesos" mentions money without saying which:
mentions_currency is true, named_currency is None, and the user is asked again.
"""

from __future__ import annotations

import re

# ISO 4217 active codes
ISO_CODES: frozenset[str] = frozenset(
    """
    AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB
    BRL BSD BTN BWP BYN BZD CAD CDF CHF CLP CNY COP CRC CUP CVE CZK DJF DKK DOP
    DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF
    IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK
    LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR MZN
    NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF
    SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT TND
    TOP TRY TTD TWD TZS UAH UGX USD UYU UZS VES VND VUV WST XAF XCD XCG XOF XPF
    YER ZAR ZMW ZWG
    """.split()  # noqa: SIM905 - a compact table reads better than 160 literals
)
# codes no one writes as an ordinary word, recognised in any case
_COMMON_CODES: frozenset[str] = frozenset(
    "USD CAD EUR GBP MXN AUD NZD JPY CHF SEK NOK DKK PLN BRL INR CNY HKD SGD ZAR".split()  # noqa: SIM905
)
_WORDS: tuple[tuple[str, str], ...] = (
    (r"(us|u\.s\.|american) dollars?", "USD"),
    (r"canadian( dollars?)?|loonies?", "CAD"),
    (r"australian dollars?", "AUD"),
    (r"euros?", "EUR"),
    (r"(british )?pounds?( sterling)?|sterling|quid", "GBP"),
    (r"mexican pesos?", "MXN"),
    (r"yen", "JPY"),
    (r"swiss francs?", "CHF"),
)
_SIGNS: tuple[tuple[str, str], ...] = (
    (r"(?<![a-z])(us|u\.s\.)\$", "USD"),
    (r"(?<![a-z])(c|ca|cad)\$", "CAD"),
    (r"(?<![a-z])(a|au)\$", "AUD"),
    (r"(?<![a-z])(mx|mex)\$", "MXN"),
    (r"(?<![a-z])nz\$", "NZD"),
    (r"€", "EUR"),
    (r"£", "GBP"),
    (r"¥", "JPY"),
)
_AMBIGUOUS = re.compile(r"\$|\b(dollars?|bucks|pesos?)\b")
_TOKEN = re.compile(r"\b[A-Za-z]{3}\b")


def currencies_in(text: str) -> frozenset[str]:
    """Every currency the text names, as ISO codes."""
    plain = " ".join(text.casefold().split())
    found: set[str] = set()
    for pattern, code in _WORDS:
        if re.search(rf"\b({pattern})\b", plain):
            found.add(code)
    for pattern, code in _SIGNS:
        if re.search(pattern, plain):
            found.add(code)
    alone = text.strip()
    for token in _TOKEN.findall(text):
        code = token.upper()
        if code not in ISO_CODES:
            continue
        if code in _COMMON_CODES or token == code or token == alone:
            found.add(code)
    return frozenset(found)


def named_currency(text: str) -> str | None:
    """The one currency the text names; None when it names none, or several."""
    found = currencies_in(text)
    return next(iter(found)) if len(found) == 1 else None


def mentions_currency(text: str) -> bool:
    """True when the text names a currency or mentions money ambiguously ("$")."""
    if currencies_in(text):
        return True
    return _AMBIGUOUS.search(" ".join(text.casefold().split())) is not None


def stated_currency(text: str, proposed: str | None) -> str | None:
    """The currency a message states for a budget a model read from it.

    The model's code stands if the text names it; otherwise the one currency the
    text names; otherwise None, so the shopper asks instead of guessing.
    """
    found = currencies_in(text)
    code = (proposed or "").strip().upper()
    if code in found:
        return code
    return next(iter(found)) if len(found) == 1 else None
