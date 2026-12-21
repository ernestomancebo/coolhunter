"""What the model may know about a search without seeing a listing (ADR 0017).

Two facts, computed in code from the profile: how many of the search's ranked
results cost more than the person's budget, and whether the colour they asked
for is outside their season's palette. The model words the check-in; it never sees a price,
title or shop.
"""

from collections.abc import Iterable

from coolhunter_api.domain.catalog import CatalogProduct
from coolhunter_api.domain.palette_match import PaletteFit, palette_fit
from coolhunter_api.domain.profile import BudgetPreference, ColourFact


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


def colour_clash(colour: str | None, season: ColourFact | None) -> bool | None:
    """Warn only about a resolved shade outside the confirmed palette."""
    if not colour or season is None:
        return None
    fit = palette_fit(colour, season.season)
    if fit == PaletteFit.UNKNOWN:
        return None
    return fit == PaletteFit.CLASH
