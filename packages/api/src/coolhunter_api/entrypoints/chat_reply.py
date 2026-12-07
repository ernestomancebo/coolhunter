"""Render the chat agent's reply as one Keiki message. Pure, no I/O.

The agent's text carries neither links nor prices: the Listings it names are printed
from the store by id (title, price, merchant and a safe link), and the Price bands of
the garments it asked about this turn are recomputed from the store. Money amounts
and links in the agent's text are dropped, since only the store's are trusted.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from coolhunter_api.application.chat_tools import matches_of
from coolhunter_api.application.ports import AgentReply, ConversationState
from coolhunter_api.domain.conversation import StoredListing
from coolhunter_api.domain.price_bands import Band, price_bands
from coolhunter_api.entrypoints.keiki_reply import (
    clip,
    plain,
    safe_link,
    shown_link,
)
from coolhunter_api.platform.text import drop_amounts, drop_urls

LIMIT = 1500
MAX_ENTRIES = 9
MAX_BAND_LINES = 2
_MAX_TEXT = 800
_MAX_TITLE = 100
_MAX_NAME = 40
_SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£"}


def _entry(listing: StoredListing) -> str | None:
    link = shown_link(listing.link)
    if not safe_link(link):
        return None
    price = (
        " ".join(p for p in (plain(str(listing.price)), plain(listing.currency)) if p)
        if listing.price is not None
        else ""
    )
    title = clip(plain(listing.title), _MAX_TITLE)
    head = ", ".join(p for p in (title, price, plain(listing.merchant)) if p)
    return f"{head}\n{link}" if head else link


def _amount(value: Decimal) -> str:
    return str(int(value)) if value == value.to_integral_value() else f"{value:.2f}"


def _money(value: Decimal, currency: str) -> str:
    code = plain(currency).upper()
    symbol = _SYMBOLS.get(code)
    return f"{symbol}{_amount(value)}" if symbol else f"{_amount(value)} {code}"


def _choices(count: int) -> str:
    numbers = [str(i) for i in range(1, count + 1)]
    return ", ".join(numbers[:-1]) + " or " + numbers[-1]


def _band_line(name: str, bands: Sequence[Band]) -> str:
    offers = "  ".join(
        f"{b.index}) around {_money(b.label, b.currency)}" for b in bands
    )
    return (
        f"Budget for {name}: {offers} — reply with {_choices(len(bands))} "
        "or a max price"
    )


def _band_lines(state: ConversationState, banded: Sequence[int]) -> list[str]:
    lines: list[str] = []
    garments = {g.id: g for g in state.garments}
    for garment_id in dict.fromkeys(banded):
        garment = garments.get(garment_id)
        if garment is None:
            continue
        rows = sorted(
            (state.listings[i] for i in garment.listing_ids if i in state.listings),
            key=lambda x: x.rank,
        )
        bands = price_bands(matches_of(rows))
        if bands is None:
            continue
        name = clip(plain(garment.class_name), _MAX_NAME) or "this garment"
        label = plain(garment.person_label)
        lines.append(_band_line(f"{name} ({label})" if label else name, bands))
        if len(lines) == MAX_BAND_LINES:
            break
    return lines


def render(
    reply: AgentReply,
    state: ConversationState,
    banded: Sequence[int] = (),
    note: str | None = None,
    limit: int = LIMIT,
) -> str:
    """One message: note and agent text, the named Listings, then the band lines.

    Entries are dropped whole from the end to stay within `limit`; a link is never cut.
    Returns "" when there is nothing to say.
    """
    text = clip(plain(drop_urls(drop_amounts(reply.text))), _MAX_TEXT)
    head = " ".join(p for p in (plain(note), text) if p)
    entries: list[str] = []
    for listing_id in dict.fromkeys(reply.listing_ids):
        listing = state.listings.get(listing_id)
        entry = _entry(listing) if listing is not None else None
        if entry is not None:
            entries.append(entry)
        if len(entries) == MAX_ENTRIES:
            break
    bands = "\n".join(_band_lines(state, banded))
    if not (text or entries or bands):
        return ""
    for kept in range(len(entries), -1, -1):
        message = "\n\n".join(p for p in (head, *entries[:kept], bands) if p)
        if len(message) <= limit:
            return message
    return clip(message, limit)
