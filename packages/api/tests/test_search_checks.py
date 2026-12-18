"""The two facts a search gives the model in place of a listing."""

from datetime import UTC, datetime
from decimal import Decimal

from coolhunter_api.application.search_checks import colour_clash, over_budget_count
from coolhunter_api.domain.catalog import CatalogProduct, CatalogVariant
from coolhunter_api.domain.profile import BudgetPreference, ColourFact, Season

NOW = datetime(2026, 12, 18, tzinfo=UTC)


def product(price, currency="USD"):
    return CatalogProduct(
        id=f"p{price}",
        title="x",
        image_url=None,
        variants=(
            CatalogVariant(
                id="v",
                title="x",
                price=Decimal(price),
                currency=currency,
                available=True,
                seller="s",
                url="https://example.com",
                options={},
            ),
        ),
    )


def budget(amount=80, currency="USD", kind="max_price"):
    return BudgetPreference(
        kind=kind,
        max_price=Decimal(amount) if kind == "max_price" else None,
        currency=currency,
        confirmed_at=NOW,
    )


def test_it_counts_the_products_over_the_max_price():
    shown = [product("60"), product("80"), product("180")]
    assert over_budget_count(shown, budget(80)) == 1


def test_it_is_unknown_without_a_max_price_or_in_another_currency():
    assert over_budget_count([product("60")], None) is None
    assert over_budget_count([product("60")], budget(kind="middle_band")) is None
    assert over_budget_count([product("60", "EUR")], budget(80, "USD")) is None


def test_a_colour_outside_the_palette_is_a_clash_and_one_inside_is_not():
    warm_autumn = ColourFact(season=Season.WARM_AUTUMN, confirmed_at=NOW)
    assert colour_clash("icy pastel pink", warm_autumn) is True
    assert colour_clash("pale lilac", warm_autumn) is True
    palette_word = next(
        iter(
            __import__("coolhunter_api.domain.profile", fromlist=["x"]).PALETTES[
                Season.WARM_AUTUMN
            ]
        )
    )
    assert colour_clash(palette_word, warm_autumn) is False


def test_it_is_unknown_with_no_colour_asked_or_no_season_saved():
    warm_autumn = ColourFact(season=Season.WARM_AUTUMN, confirmed_at=NOW)
    assert colour_clash(None, warm_autumn) is None
    assert colour_clash("", warm_autumn) is None
    assert colour_clash("red", None) is None
