"""The two facts a search gives the model in place of a listing."""

from decimal import Decimal

import pytest
from coolhunter_api.application.search_checks import colour_clash, over_budget_count
from coolhunter_api.domain.profile import (
    PALETTES,
    BudgetPreference,
    ColourFact,
    Season,
)
from coolhunter_api.testing import NOW

WARM_AUTUMN = ColourFact(season=Season.WARM_AUTUMN, confirmed_at=NOW)


def budget(amount=80, currency="USD", kind="max_price"):
    return BudgetPreference(
        kind=kind,
        max_price=Decimal(amount) if kind == "max_price" else None,
        currency=currency,
        confirmed_at=NOW,
    )


def test_it_counts_the_products_over_the_max_price(make_product):
    shown = [make_product(price) for price in ("60", "80", "180")]
    assert over_budget_count(shown, budget(80)) == 1


@pytest.mark.parametrize(
    ("price", "currency", "saved"),
    [
        ("60", "USD", None),
        ("60", "USD", budget(kind="middle_band")),
        ("60", "EUR", budget(80, "USD")),
    ],
    ids=["no budget", "a band, not a max price", "another currency"],
)
def test_it_is_unknown_without_a_max_price_or_in_another_currency(
    make_product, price, currency, saved
):
    assert over_budget_count([make_product(price, currency)], saved) is None


@pytest.mark.parametrize(
    ("colour", "clash"),
    [
        ("icy pastel pink", True),
        ("pale lilac", True),
        (next(iter(PALETTES[Season.WARM_AUTUMN])), False),
        ("camel", False),
    ],
    ids=["icy", "pale", "in the palette", "a neutral"],
)
def test_a_colour_outside_the_palette_is_a_clash_and_one_inside_is_not(colour, clash):
    assert colour_clash(colour, WARM_AUTUMN) is clash


@pytest.mark.parametrize(
    ("colour", "fact"),
    [
        (None, WARM_AUTUMN),
        ("", WARM_AUTUMN),
        ("red", None),
        ("green", WARM_AUTUMN),
        ("unknown shade", WARM_AUTUMN),
    ],
    ids=[
        "no colour",
        "empty colour",
        "no season saved",
        "colour family",
        "unknown shade",
    ],
)
def test_it_is_unknown_with_no_colour_asked_or_no_season_saved(colour, fact):
    assert colour_clash(colour, fact) is None
