"""What the model may know about a search without seeing a listing (ADR 0017).

Two facts, computed in code from the profile: how many of the shown results cost
more than the person's budget, and whether the colour they asked for is outside
their season's palette. The model words the check-in; it never sees a price,
title or shop.
"""

import re
from collections.abc import Iterable

from coolhunter_api.domain.catalog import CatalogProduct
from coolhunter_api.domain.profile import BudgetPreference, ColourFact

_WORD = re.compile(r"[a-z]+")


def over_budget_count(
    products: Iterable[CatalogProduct], budget: BudgetPreference | None
) -> int | None:
    """Products whose cheapest variant is over the max price; None with no max price
    to compare, or when a product is priced in another currency than the budget."""
    if budget is None or budget.kind != "max_price" or budget.max_price is None:
        return None
    over = 0
    for product in products:
        prices = [v.price for v in product.variants if v.currency == budget.currency]
        if not prices:
            return None
        over += min(prices) > budget.max_price
    return over


def _words(text: str) -> frozenset[str]:
    return frozenset(_WORD.findall(text.lower()))


def colour_clash(colour: str | None, season: ColourFact | None) -> bool | None:
    """True when the asked colour shares no word with any colour of the season's
    palette or neutrals; None when no colour was asked or no season is saved. A heuristic on
    plain colour words: "navy" is outside a palette that never says it, so the model
    words it as "may feel off", never as a verdict."""
    if not colour or season is None:
        return None
    asked = _words(colour)
    if not asked:
        return None
    return not any(asked & _words(name) for name in (*season.palette, *season.neutrals))
