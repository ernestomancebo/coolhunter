"""Text clean-up shared by the layers that print model text. Pure, stdlib only."""

from __future__ import annotations

import re

# a word shaped like a domain, with an optional path: shop.example, evil.com/deal
_DOMAIN = re.compile(r"[\w-]+(?:\.[\w-]+)+(?:/\S*)?")
_EDGES = "()[]<>{}\"'`.,;:!?*"

_CURRENCY_SYMBOL = r"[$€£¥₹₩]"
_CODE = r"(?:USD|EUR|GBP|CAD|AUD|MXN|JPY|CHF|INR|BRL)"
_WORD = r"(?:dollars?|euros?|pounds?|bucks|quid|yen)"
_NUMBER = r"\d[\d,.]{0,15}"
_AMOUNT = re.compile(
    rf"(?:[A-Z]{{0,3}}{_CURRENCY_SYMBOL}\s?{_NUMBER}"
    rf"|\b{_CODE}\s?{_NUMBER}"
    rf"|{_NUMBER}\s?(?:{_CURRENCY_SYMBOL}|{_CODE}\b|{_WORD}\b))",
    re.IGNORECASE,
)
# a whole markdown link, its text included: [two words](evil.com)
_MARKDOWN_LINK = re.compile(r"\[[^\]\n]{0,200}\]\([^)\n]{0,500}\)")
# a space a removed amount left before punctuation: "is , see" -> "is, see"
_TIGHT = re.compile(r" ([,.;:!?])")


def _is_link(token: str) -> bool:
    if "://" in token or "](" in token:  # a URL, or a markdown link [text](target)
        return True
    bare = token.strip(_EDGES).lower()
    return bare.startswith("www.") or _DOMAIN.fullmatch(bare) is not None


def drop_urls(text: str) -> str:
    """The text without any link-like word, each line's spacing collapsed, lines kept.

    A markdown link goes whole. A word is dropped when it holds `://` or `](`, starts with `www.` or
    is shaped like a domain with an optional path (`evil.com/deal`). Dotted numbers
    such as `9.5` are dropped too: the rule is wide on purpose.
    """
    lines = [
        " ".join(w for w in line.split() if not _is_link(w))
        for line in _MARKDOWN_LINK.sub(" ", text).splitlines()
    ]
    return "\n".join(lines).strip()


def drop_amounts(text: str) -> str:
    """The text without money amounts ($12.99, 12.99 USD, €40, 40 EUR, 40 dollars)."""
    cleaned = _AMOUNT.sub(" ", text)
    lines = [_TIGHT.sub(r"\1", " ".join(line.split())) for line in cleaned.splitlines()]
    return "\n".join(lines).strip()
