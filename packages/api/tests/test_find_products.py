from datetime import UTC, datetime
from decimal import Decimal

from coolhunter_api.application.find_products import (
    Busy,
    Exhausted,
    FindProducts,
    LastSearch,
    NeedCountry,
    NeedCurrency,
    NeedQuery,
    NoResults,
    Results,
)
from coolhunter_api.application.ports import (
    Intent,
    SearchAsk,
    StatedBudget,
    StatedFacts,
    StatedSize,
)
from coolhunter_api.application.search_checks import over_budget_count
from coolhunter_api.domain.catalog import (
    CatalogFilters,
    CatalogPage,
    CatalogProduct,
    CatalogVariant,
    GarmentRequest,
)
from coolhunter_api.domain.garment_vocabulary import ClothingKey
from coolhunter_api.domain.palette_colours import SHADES
from coolhunter_api.domain.profile import (
    NEUTRALS,
    PALETTES,
    BudgetPreference,
    ColourFact,
    CountryFact,
    CurrencyFact,
    GenderFact,
    PersonalStyleFact,
    Profile,
    Season,
    SizeFact,
)
from coolhunter_api.domain.style_quiz import StyleResult
from coolhunter_api.platform.errors import CatalogBusy, UpstreamError
from coolhunter_api.testing import FakeCatalog, sync

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _variant(pid: str, n: int, size: str, colour: str = "Grey", ok: bool = True):
    return CatalogVariant(
        id=f"{pid}/v{n}",
        title=f"{size} / {colour}",
        price=Decimal(40),
        currency="GBP",
        available=ok,
        seller="Test shop",
        url="https://example.test/p",
        options={"Size": size, "Color": colour},
    )


def _product(n: int, sizes=("M",), colour="Grey", title=None, ok=True):
    pid = f"gid://shopify/p/test-{n}"
    return CatalogProduct(
        id=pid,
        title=title or f"Test coat {n}",
        image_url=None,
        variants=tuple(_variant(pid, i, s, colour, ok) for i, s in enumerate(sizes)),
    )


def _page(*products, cursor=None):
    return CatalogPage(products=tuple(products), cursor=cursor)


def _profile(country="GB", season=None, size=None, budget=None):
    return Profile(
        country=None
        if country is None
        else CountryFact(code=country, confirmed_at=NOW),
        colour=None if season is None else ColourFact(season=season, confirmed_at=NOW),
        sizes=()
        if size is None
        else (SizeFact(garment_class=size[0], value=size[1], confirmed_at=NOW),),
        budget=budget,
    )


def _with_gender(value):
    return _profile().model_copy(
        update={
            "gender": None
            if value is None
            else GenderFact(value=value, confirmed_at=NOW)
        }
    )


def _find(**kw) -> Intent:
    kw.setdefault("kind", "find")
    if kw["kind"] == "find":
        kw.setdefault("query", "coat")
    return Intent(**kw)


@sync
async def test_need_country_without_country_or_single_country_currency():
    found = await FindProducts(FakeCatalog())(_find(), _profile(None), None)
    assert found == NeedCountry()
    eur = BudgetPreference(
        kind="max_price", max_price=Decimal(90), currency="EUR", confirmed_at=NOW
    )
    found = await FindProducts(FakeCatalog())(_find(), _profile(None, budget=eur), None)
    assert found == NeedCountry()


@sync
async def test_country_from_gbp_budget():
    gbp = BudgetPreference(
        kind="max_price", max_price=Decimal(90), currency="GBP", confirmed_at=NOW
    )
    catalog = FakeCatalog()
    found = await FindProducts(catalog)(_find(), _profile(None, budget=gbp), None)
    assert isinstance(found, NoResults)
    assert catalog.searches[0][1].country == "GB"
    assert catalog.searches[0][1].max_price == Decimal(90)


@sync
async def test_message_budget_wins_over_profile():
    usd = BudgetPreference(
        kind="max_price", max_price=Decimal(200), currency="USD", confirmed_at=NOW
    )
    intent = _find(
        facts=StatedFacts(
            budget=StatedBudget(kind="max_price", max_price=Decimal(80), currency="GBP")
        )
    )
    catalog = FakeCatalog()
    await FindProducts(catalog)(intent, _profile("US", budget=usd), None)
    filters = catalog.searches[0][1]
    assert (filters.max_price, filters.currency) == (Decimal(80), "GBP")


@sync
async def test_size_filter_from_garment_class():
    catalog = FakeCatalog()
    intent = _find(
        search=SearchAsk(garment_class="outer", colour="black", gender="Female")
    )
    await FindProducts(catalog)(intent, _profile(size=("outer", "M")), None)
    filters = catalog.searches[0][1]
    assert filters.sizes == ("M",)
    assert filters.colours == ("black",)
    assert filters.gender == "Female"


@sync
async def test_palette_ranks_but_does_not_filter():
    plain = _product(1, colour="Grey")
    coral = _product(2, colour="Coral")
    catalog = FakeCatalog(pages=[_page(plain, coral)])
    found = await FindProducts(catalog)(
        _find(), _profile(season=Season.WARM_SPRING), None
    )
    assert isinstance(found, Results)
    assert [p.id for p in found.shown] == [coral.id, plain.id]
    assert catalog.searches[0][1].colours == ()


@sync
async def test_a_gift_search_does_not_rank_by_the_shoppers_palette():
    plain = _product(1, colour="Grey")
    coral = _product(2, colour="Coral")
    catalog = FakeCatalog(pages=[_page(plain, coral)])
    found = await FindProducts(catalog)(
        GarmentRequest(description="coat", scope="other"),
        _profile(season=Season.WARM_SPRING),
        None,
    )
    assert isinstance(found, Results)
    assert [p.id for p in found.shown] == [plain.id, coral.id]


@sync
async def test_in_size_variant_ranked_first():
    out = _product(1, sizes=("S",), colour="Coral")
    inside = _product(2, sizes=("S", "M"), colour="Grey")
    catalog = FakeCatalog(pages=[_page(out, inside)])
    intent = _find(search=SearchAsk(garment_class="outer"))
    found = await FindProducts(catalog)(
        intent,
        _profile(season=Season.WARM_SPRING, size=("outer", "M")),
        None,
    )
    assert isinstance(found, Results)
    assert [p.id for p in found.shown] == [inside.id, out.id]
    assert found.items[0].variant_id == f"{inside.id}/v1"


@sync
async def test_best_variant_prefers_available_in_size():
    pid = "gid://shopify/p/test-1"
    product = CatalogProduct(
        id=pid,
        title="Test coat",
        image_url=None,
        variants=(
            _variant(pid, 0, "M", ok=False),
            _variant(pid, 1, "S"),
            _variant(pid, 2, "M"),
        ),
    )
    found = await FindProducts(FakeCatalog(pages=[_page(product)]))(
        _find(search=SearchAsk(garment_class="outer")),
        _profile(size=("outer", "M")),
        None,
    )
    assert found.items[0].variant_id == f"{pid}/v2"


@sync
async def test_more_uses_last_cursor():
    last = LastSearch(
        query="wool coat", filters=CatalogFilters(country="GB"), cursor="c1"
    )
    catalog = FakeCatalog(pages=[_page(_product(1), cursor="c2")])
    intent = _find(kind="revise", search=SearchAsk(more=True))
    found = await FindProducts(catalog)(intent, _profile(), last)
    assert catalog.searches[0][0] == "wool coat"
    assert catalog.searches[0][2] == "c1"
    assert isinstance(found, Results)
    assert found.search.cursor == "c2"
    assert not found.fresh_restart


@sync
async def test_more_sends_last_filters_verbatim():
    filters = CatalogFilters(country="GB", sizes=("M",), colours=("red",))
    last = LastSearch(query="wool coat", filters=filters, cursor="c1")
    catalog = FakeCatalog()
    intent = _find(
        kind="revise",
        search=SearchAsk(more=True, colour="black", garment_class="outer"),
    )
    profile = _profile("US", size=("outer", "L"))
    await FindProducts(catalog)(intent, profile, last)
    assert catalog.searches == [("wool coat", filters, "c1")]


@sync
async def test_revise_price_without_currency_uses_last_currency():
    filters = CatalogFilters(country="GB", max_price=Decimal(90), currency="GBP")
    last = LastSearch(query="coat", filters=filters, cursor="c1")
    intent = _find(
        kind="revise",
        facts=StatedFacts(budget=StatedBudget(kind="max_price", max_price=Decimal(50))),
    )
    catalog = FakeCatalog()
    await FindProducts(catalog)(intent, _profile(), last)
    sent = catalog.searches[0][1]
    assert (sent.max_price, sent.currency) == (Decimal(50), "GBP")


@sync
async def test_palette_matches_whole_phrases_in_titles_when_variant_has_no_colour():
    tailored = _product(1, colour="", title="Test tailored coat")
    red = _product(2, colour="", title="Test true red coat")
    catalog = FakeCatalog(pages=[_page(tailored, red)])
    found = await FindProducts(catalog)(
        _find(), _profile(season=Season.BRIGHT_WINTER), None
    )
    assert [p.id for p in found.shown] == [red.id, tailored.id]


@sync
async def test_specific_shades_rank_ahead_of_generic_or_clashing_colours():
    vivid = _product(1, colour="Vivid Emerald")
    generic = _product(2, colour="Green")
    sage = _product(3, colour="Sage Green")
    found = await FindProducts(FakeCatalog(pages=[_page(vivid, generic, sage)]))(
        _find(), _profile(season=Season.SOFT_AUTUMN), None
    )
    assert [p.id for p in found.shown] == [sage.id, generic.id, vivid.id]


@sync
async def test_palette_ranks_the_displayed_variant_and_not_an_unavailable_sibling():
    pid = "gid://shopify/p/test-1"
    product = CatalogProduct(
        id=pid,
        title="Sage coat",
        image_url=None,
        variants=(
            _variant(pid, 0, "M", "Sage", ok=False),
            _variant(pid, 1, "M", "Vivid Emerald"),
        ),
    )
    sage = _product(2, colour="Sage")
    found = await FindProducts(FakeCatalog(pages=[_page(product, sage)]))(
        _find(search=SearchAsk(garment_class="outer")),
        _profile(season=Season.SOFT_AUTUMN, size=("outer", "M")),
        None,
    )
    assert [p.id for p in found.shown] == [sage.id, product.id]
    assert found.items[1].variant_id == f"{pid}/v1"


@sync
async def test_palette_prefers_the_matching_variant_in_the_requested_size():
    pid = "gid://shopify/p/test-1"
    product = CatalogProduct(
        id=pid,
        title="Coat",
        image_url=None,
        variants=(
            _variant(pid, 0, "M", "Vivid Emerald"),
            _variant(pid, 1, "M", "Sage"),
        ),
    )
    found = await FindProducts(FakeCatalog(pages=[_page(product)]))(
        _find(search=SearchAsk(garment_class="outer")),
        _profile(season=Season.SOFT_AUTUMN, size=("outer", "M")),
        None,
    )
    assert found.items[0].variant_id == f"{pid}/v1"


@sync
async def test_explicit_colour_overrides_season_when_choosing_variant():
    pid = "gid://shopify/p/test-1"
    product = CatalogProduct(
        id=pid,
        title="Coat",
        image_url=None,
        variants=(
            _variant(pid, 0, "M", "Sage"),
            _variant(pid, 1, "M", "Vivid Emerald"),
        ),
    )
    catalog = FakeCatalog(pages=[_page(product)])
    found = await FindProducts(catalog)(
        _find(search=SearchAsk(garment_class="outer", colour="vivid emerald")),
        _profile(season=Season.SOFT_AUTUMN, size=("outer", "M")),
        None,
    )
    assert catalog.searches[0][1].colours == ("vivid emerald",)
    assert found.items[0].variant_id == f"{pid}/v1"


@sync
async def test_revise_without_more_reuses_query_with_new_price():
    last = LastSearch(
        query="wool coat", filters=CatalogFilters(country="GB"), cursor="c1"
    )
    intent = _find(
        kind="revise",
        facts=StatedFacts(
            budget=StatedBudget(kind="max_price", max_price=Decimal(50), currency="GBP")
        ),
    )
    catalog = FakeCatalog()
    await FindProducts(catalog)(intent, _profile(), last)
    query, filters, cursor = catalog.searches[0]
    assert (query, cursor, filters.max_price) == ("wool coat", None, Decimal(50))


@sync
async def test_revise_without_last_is_find():
    catalog = FakeCatalog()
    await FindProducts(catalog)(
        _find(kind="revise", query="red scarf"), _profile(), None
    )
    assert catalog.searches[0][0] == "red scarf"
    assert catalog.searches[0][2] is None


class _StaleCursor(FakeCatalog):
    async def search(self, query, filters, cursor=None):
        if cursor is not None:
            self.searches.append((query, filters, cursor))
            raise UpstreamError("stale cursor")
        return await super().search(query, filters, cursor)


@sync
async def test_stale_cursor_restarts():
    last = LastSearch(query="coat", filters=CatalogFilters(country="GB"), cursor="old")
    catalog = _StaleCursor(pages=[_page(_product(1))])
    found = await FindProducts(catalog)(
        _find(kind="revise", search=SearchAsk(more=True)), _profile(), last
    )
    assert isinstance(found, Results)
    assert found.fresh_restart
    assert [s[2] for s in catalog.searches] == ["old", None]


class _Busy(FakeCatalog):
    async def search(self, query, filters, cursor=None):
        raise CatalogBusy("busy")


@sync
async def test_busy():
    assert await FindProducts(_Busy())(_find(), _profile(), None) == Busy()


@sync
async def test_keeps_every_ranked_ref_and_product():
    catalog = FakeCatalog(pages=[_page(*(_product(n) for n in range(10)))])
    found = await FindProducts(catalog)(_find(), _profile(), None)
    # the product workspace pages through every ranked ref
    assert len(found.items) == 10
    assert len(found.shown) == 10


def _priced(product: CatalogProduct, price: int) -> CatalogProduct:
    return product.model_copy(
        update={
            "variants": tuple(
                v.model_copy(update={"price": Decimal(price)}) for v in product.variants
            )
        }
    )


@sync
async def test_every_ranked_product_counts_against_the_budget():
    products = [_product(n) if n < 7 else _priced(_product(n), 200) for n in range(9)]
    catalog = FakeCatalog(pages=[_page(*products)])
    found = await FindProducts(catalog)(_find(), _profile(), None)
    assert isinstance(found, Results)
    budget = BudgetPreference(
        kind="max_price", max_price=Decimal(80), currency="GBP", confirmed_at=NOW
    )
    # products 7 and 8 rank past the sixth: they still count
    assert over_budget_count(found.shown, budget) == 2


def test_every_palette_colour_mapped():
    names = {c for palette in (*PALETTES.values(), *NEUTRALS.values()) for c in palette}
    assert names <= set(SHADES)
    assert all(SHADES[n].hex for n in names)


@sync
async def test_a_country_stated_in_the_message_comes_first():
    catalog = FakeCatalog()
    stated = _find(facts=StatedFacts(country="GB"))

    found = await FindProducts(catalog)(stated, _profile(None), None)

    assert isinstance(found, NoResults)
    assert catalog.searches[0][1].country == "GB"
    # ahead of the saved country too
    await FindProducts(catalog)(stated, _profile("US"), None)
    assert catalog.searches[1][1].country == "GB"


@sync
async def test_more_keeps_the_last_filters_whatever_country_is_stated():
    catalog = FakeCatalog()
    last = LastSearch(
        query="wool coat", filters=CatalogFilters(country="US"), cursor="c1"
    )
    more = Intent(
        kind="revise", search=SearchAsk(more=True), facts=StatedFacts(country="GB")
    )

    await FindProducts(catalog)(more, _profile(None), last)

    assert catalog.searches[0] == ("wool coat", last.filters, "c1")


@sync
async def test_more_after_the_last_page_is_exhausted_without_a_search():
    last = LastSearch(
        query="wool coat", filters=CatalogFilters(country="GB"), cursor=None
    )
    catalog = FakeCatalog(pages=[_page(_product(1))])

    found = await FindProducts(catalog)(
        _find(kind="revise", search=SearchAsk(more=True)), _profile(), last
    )

    assert found == Exhausted(search=last)
    assert catalog.searches == []


@sync
async def test_a_revise_keeps_the_last_searchs_country():
    catalog = FakeCatalog()
    find = FindProducts(catalog)
    first = await find(_find(facts=StatedFacts(country="GB")), _profile(None), None)
    assert isinstance(first, NoResults)
    cheaper = _find(
        kind="revise",
        facts=StatedFacts(
            budget=StatedBudget(kind="max_price", max_price=Decimal(50), currency="GBP")
        ),
    )

    found = await find(cheaper, _profile(None), first.search)

    assert isinstance(found, NoResults)
    assert catalog.searches[1][1].country == "GB"
    assert catalog.searches[1][1].max_price == Decimal(50)


@sync
async def test_a_country_stated_in_a_revise_wins_over_the_last_one():
    catalog = FakeCatalog()
    last = LastSearch(query="coat", filters=CatalogFilters(country="GB"), cursor="c1")
    revise = _find(kind="revise", facts=StatedFacts(country="FR"))

    await FindProducts(catalog)(revise, _profile("US"), last)

    assert catalog.searches[0][1].country == "FR"


@sync
async def test_a_size_stated_for_the_class_wins_over_the_profile():
    catalog = FakeCatalog()
    intent = _find(
        search=SearchAsk(garment_class="outer"),
        facts=StatedFacts(sizes=(StatedSize(garment_class="outer", value="L"),)),
    )

    await FindProducts(catalog)(intent, _profile(size=("outer", "M")), None)

    assert catalog.searches[0][1].sizes == ("L",)


@sync
async def test_a_size_stated_for_another_class_does_not_filter():
    catalog = FakeCatalog()
    intent = _find(
        search=SearchAsk(garment_class="outer"),
        facts=StatedFacts(sizes=(StatedSize(garment_class="pants", value="32"),)),
    )

    await FindProducts(catalog)(intent, _profile(size=("outer", "M")), None)

    assert catalog.searches[0][1].sizes == ("M",)


@sync
async def test_without_a_query_the_routers_colour_and_garment_are_searched():
    catalog = FakeCatalog()
    intent = Intent(
        kind="find",
        garments=("jacket",),
        search=SearchAsk(colour="black", garment_class="outer"),
    )

    await FindProducts(catalog)(intent, _profile(), None)

    assert catalog.searches[0][0] == "black jacket"


@sync
async def test_without_a_query_or_garment_words_the_class_is_searched():
    catalog = FakeCatalog()
    intent = Intent(kind="find", search=SearchAsk(garment_class="outer"))

    await FindProducts(catalog)(intent, _profile(), None)

    assert catalog.searches[0][0] == "coat"


@sync
async def test_without_any_reading_it_asks_what_without_a_search():
    catalog = FakeCatalog()

    found = await FindProducts(catalog)(Intent(kind="find"), _profile(None), None)

    assert found == NeedQuery()
    assert catalog.searches == []


@sync
async def test_country_from_a_stated_budget_currency():
    catalog = FakeCatalog()
    intent = _find(
        facts=StatedFacts(
            budget=StatedBudget(kind="max_price", max_price=Decimal(80), currency="GBP")
        )
    )

    found = await FindProducts(catalog)(intent, _profile(None), None)

    assert isinstance(found, NoResults)
    assert catalog.searches[0][1].country == "GB"


@sync
async def test_the_size_filter_carries_every_notation_of_the_class():
    catalog = FakeCatalog()
    profile = (
        _profile()
        .set(SizeFact(garment_class="outer", value="M", confirmed_at=NOW), NOW)
        .set(SizeFact(garment_class="outer", value="48", confirmed_at=NOW), NOW)
    )
    intent = _find(search=SearchAsk(garment_class="outer"))
    await FindProducts(catalog)(intent, profile, None)
    assert catalog.searches[0][1].sizes == ("M", "48")


@sync
async def test_a_female_profile_searches_the_female_department():
    catalog = FakeCatalog()

    await FindProducts(catalog)(_find(), _with_gender("female"), None)

    assert catalog.searches[0][1].gender == "Female"


@sync
async def test_a_male_profile_searches_the_male_department():
    catalog = FakeCatalog()

    await FindProducts(catalog)(_find(), _with_gender("male"), None)

    assert catalog.searches[0][1].gender == "Male"


@sync
async def test_non_binary_and_unset_apply_no_gender_filter():
    catalog = FakeCatalog()

    await FindProducts(catalog)(_find(), _with_gender("non-binary"), None)
    await FindProducts(catalog)(_find(), _with_gender(None), None)

    assert [s[1].gender for s in catalog.searches] == [None, None]


@sync
async def test_a_stated_gender_beats_the_profile():
    catalog = FakeCatalog()
    intent = _find(search=SearchAsk(gender="Male"))

    await FindProducts(catalog)(intent, _with_gender("female"), None)

    assert catalog.searches[0][1].gender == "Male"


@sync
async def test_a_revise_keeps_the_last_gender():
    catalog = FakeCatalog()
    last = LastSearch(
        query="coat", filters=CatalogFilters(country="GB", gender="Male"), cursor=None
    )
    revise = _find(kind="revise", facts=StatedFacts(country="GB"))

    await FindProducts(catalog)(revise, _with_gender("female"), last)
    stated = _find(kind="revise", search=SearchAsk(gender="Unisex"))
    await FindProducts(catalog)(stated, _with_gender("female"), last)

    assert catalog.searches[0][1].gender == "Male"
    assert catalog.searches[1][1].gender == "Unisex"


@sync
async def test_the_saved_currency_reaches_the_catalog_without_a_budget():
    catalog = FakeCatalog()
    profile = _profile("CA").model_copy(
        update={"currency": CurrencyFact(code="USD", confirmed_at=NOW)}
    )
    await FindProducts(catalog)(_find(), profile, None)
    filters = catalog.searches[0][1]
    assert (filters.currency, filters.max_price) == ("USD", None)


@sync
async def test_a_countrys_usual_currency_is_the_default():
    catalog = FakeCatalog()
    await FindProducts(catalog)(_find(), _profile("CA"), None)
    assert catalog.searches[0][1].currency == "CAD"


@sync
async def test_a_bare_price_cap_with_no_currency_asks_for_one():
    intent = _find(
        facts=StatedFacts(budget=StatedBudget(kind="max_price", max_price=Decimal(80)))
    )
    found = await FindProducts(FakeCatalog())(intent, _profile("CA"), None)
    assert found == NeedCurrency()


@sync
async def test_the_typed_request_searches_and_a_gift_keeps_its_scope():
    catalog = FakeCatalog([_page(_product(1), cursor="c2"), _page(_product(2))])
    find = FindProducts(catalog)
    request = GarmentRequest(description="scarf", scope="other", country="GB")
    first = await find(request, _profile("CA", size=("outer", "M")), None)
    assert isinstance(first, Results)
    assert first.search.request is not None and first.search.request.scope == "other"
    more = await find(
        GarmentRequest(description="", more=True), _profile("CA"), first.search
    )
    assert isinstance(more, Results)
    assert catalog.searches[1][2] == "c2"
    assert more.search.request is not None and more.search.request.scope == "other"


# --- personal style ranking (invented fixtures) ---


def _titled(n: int, title: str, colour: str = "Grey", **extra: str) -> CatalogProduct:
    pid = f"gid://shopify/p/test-{n}"
    variant = CatalogVariant(
        id=f"{pid}/v0",
        title="M",
        price=Decimal(40),
        currency="GBP",
        available=True,
        seller="Test shop",
        url="https://example.test/p",
        options={"Size": "M", "Color": colour, **extra},
    )
    return CatalogProduct(id=pid, title=title, image_url=None, variants=(variant,))


_QUIZ_QUESTION = {
    "colour": "colours",
    "material": "materials",
    "silhouette": "silhouette",
    "aesthetic": "aesthetics",
}


def _styled(*choices, season=None, liked=(), avoided=(), affinities=()):
    """A profile whose style quiz liked or avoided the given (category, slug,
    polarity) choices, besides any quiz option ids passed directly."""
    base = _profile(season=season)
    update: dict = {}
    option = lambda c, v: f"{_QUIZ_QUESTION[c]}.{v}"
    liked = (*liked, *(option(c, v) for c, v, p in choices if p == "like"))
    avoided = (*avoided, *(option(c, v) for c, v, p in choices if p == "avoid"))
    if liked or avoided or affinities:
        update["personal_style"] = PersonalStyleFact(
            version=1,
            answers=(),
            result=StyleResult(
                affinities=affinities,
                primary=(),
                secondary=(),
                liked=liked,
                avoided=avoided,
            ),
            confirmed_at=NOW,
        )
    return base.model_copy(update=update)


@sync
async def test_results_carry_ranked_reasons_in_item_order():
    cotton = _titled(1, "Cotton jacket")
    leather = _titled(2, "Leather jacket")
    catalog = FakeCatalog(pages=[_page(cotton, leather)])
    found = await FindProducts(catalog)(
        GarmentRequest(description="jacket"),
        _styled(("material", "leather", "like")),
        None,
    )
    assert isinstance(found, Results)
    assert [i.product_id for i in found.items] == [leather.id, cotton.id]
    assert [r.reasons for r in found.reasons] == [("Leather",), ()]
    assert len(found.reasons) == len(found.items)
    assert found.search.rank_context is not None
    assert found.search.rank_context.preferences[0].value == "leather"


@sync
async def test_a_verified_excluded_material_is_removed_and_unknown_kept_unverified():
    leather = _titled(1, "Leather jacket")
    plain = _titled(2, "Jacket")
    catalog = FakeCatalog(pages=[_page(leather, plain)])
    found = await FindProducts(catalog)(
        GarmentRequest(
            description="jacket",
            exclusions=(ClothingKey(category="material", value="leather"),),
        ),
        _profile(),
        None,
    )
    assert isinstance(found, Results)
    assert [i.product_id for i in found.items] == [plain.id]
    assert found.reasons[0].unverified == ("Leather",)


@sync
async def test_ties_keep_provider_order_and_refs_are_unique():
    products = [_titled(n, f"Jacket {n}") for n in range(5)]
    catalog = FakeCatalog(pages=[_page(*products, products[1])])
    found = await FindProducts(catalog)(
        GarmentRequest(description="jacket"),
        _styled(("material", "leather", "like")),
        None,
    )
    assert isinstance(found, Results)
    assert [i.product_id for i in found.items] == [p.id for p in products]


@sync
async def test_every_ranked_candidate_is_kept_up_to_24_with_the_next_cursor():
    catalog = FakeCatalog(
        pages=[_page(*(_product(n) for n in range(30)), cursor="next")]
    )
    found = await FindProducts(catalog)(_find(), _profile(), None)
    assert isinstance(found, Results)
    assert [i.product_id for i in found.items] == [
        f"gid://shopify/p/test-{n}" for n in range(24)
    ]
    assert len(found.reasons) == 24
    assert len(found.shown) == 24
    assert found.search.cursor == "next"


@sync
async def test_requested_colour_and_palette_rank_ahead_of_style():
    liked = _titled(1, "Leather jacket", colour="Grey")
    red = _titled(2, "Cotton jacket", colour="Red")
    catalog = FakeCatalog(pages=[_page(liked, red)])
    found = await FindProducts(catalog)(
        GarmentRequest(description="jacket", colour="red"),
        _styled(("material", "leather", "like"), season=Season.WARM_SPRING),
        None,
    )
    assert isinstance(found, Results)
    assert [i.product_id for i in found.items] == [red.id, liked.id]

    coral = _titled(3, "Cotton jacket", colour="Coral")
    clash = _titled(4, "Leather jacket", colour="Black")
    catalog = FakeCatalog(pages=[_page(clash, coral)])
    found = await FindProducts(catalog)(
        GarmentRequest(description="jacket"),
        _styled(("material", "leather", "like"), season=Season.WARM_SPRING),
        None,
    )
    assert isinstance(found, Results)
    # palette ranks ahead of a liked material but never hides the clash
    assert [i.product_id for i in found.items] == [coral.id, clash.id]
    assert "Palette-compatible shade" in found.reasons[0].reasons


@sync
async def test_a_disliked_material_ranks_down_but_stays():
    leather = _titled(1, "Leather jacket")
    plain = _titled(2, "Jacket")
    catalog = FakeCatalog(pages=[_page(leather, plain)])
    found = await FindProducts(catalog)(
        GarmentRequest(description="jacket"),
        _styled(avoided=("materials.leather",)),
        None,
    )
    assert isinstance(found, Results)
    assert [i.product_id for i in found.items] == [plain.id, leather.id]


@sync
async def test_an_exact_search_keeps_provider_relevance_and_its_words():
    cotton = _titled(1, "Cotton jacket")
    leather = _titled(2, "Leather jacket")
    catalog = FakeCatalog(pages=[_page(cotton, leather)])
    found = await FindProducts(catalog)(
        GarmentRequest(description="acme field jacket", mode="exact"),
        _styled(("material", "leather", "like")),
        None,
    )
    assert isinstance(found, Results)
    assert [i.product_id for i in found.items] == [cotton.id, leather.id]
    assert catalog.searches[0][0] == "acme field jacket"


@sync
async def test_an_open_search_blends_at_most_two_liked_terms():
    catalog = FakeCatalog(pages=[_page(_titled(1, "Jacket"))])
    await FindProducts(catalog)(
        GarmentRequest(description="jacket"),
        _styled(
            ("material", "leather", "like"),
            ("aesthetic", "minimalist", "like"),
            ("silhouette", "classic", "like"),
        ),
        None,
    )
    assert catalog.searches[0][0] == "leather minimalist jacket"


@sync
async def test_a_search_for_someone_else_ignores_the_shoppers_taste():
    leather = _titled(1, "Leather jacket")
    plain = _titled(2, "Jacket")
    catalog = FakeCatalog(pages=[_page(plain, leather)])
    found = await FindProducts(catalog)(
        GarmentRequest(
            description="jacket",
            scope="other",
            exclusions=(ClothingKey(category="material", value="cotton"),),
        ),
        _styled(("material", "leather", "like")),
        None,
    )
    assert isinstance(found, Results)
    assert [i.product_id for i in found.items] == [plain.id, leather.id]
    assert catalog.searches[0][0] == "jacket"
    context = found.search.rank_context
    assert context is not None and context.preferences == () and context.season is None


@sync
async def test_the_selected_variant_not_an_unavailable_sibling_gives_evidence():
    pid = "gid://shopify/p/test-1"

    def variant(n, material, ok):
        return CatalogVariant(
            id=f"{pid}/v{n}",
            title="M",
            price=Decimal(40),
            currency="GBP",
            available=ok,
            seller="Test shop",
            url="https://example.test/p",
            options={"Size": "M", "Material": material},
        )

    product = CatalogProduct(
        id=pid,
        title="Jacket",
        image_url=None,
        variants=(variant(0, "Leather", False), variant(1, "Cotton", True)),
    )
    catalog = FakeCatalog(pages=[_page(product)])
    found = await FindProducts(catalog)(
        GarmentRequest(
            description="jacket",
            exclusions=(ClothingKey(category="material", value="leather"),),
        ),
        _profile(),
        None,
    )
    assert isinstance(found, Results)
    assert found.items[0].variant_id == f"{pid}/v1"
    assert not found.reasons[0].excluded


@sync
async def test_page_runs_the_recorded_criteria_and_rank_context():
    cotton = _titled(1, "Cotton jacket")
    leather = _titled(2, "Leather jacket")
    catalog = FakeCatalog(
        pages=[_page(_titled(9, "Jacket"), cursor="c1"), _page(cotton, leather)]
    )
    finder = FindProducts(catalog)
    first = await finder(
        GarmentRequest(description="jacket"),
        _styled(("material", "leather", "like")),
        None,
    )
    assert isinstance(first, Results)
    found = await finder.page(first.search, "c1")
    assert isinstance(found, Results)
    assert catalog.searches[1] == (first.search.query, first.search.filters, "c1")
    assert [i.product_id for i in found.items] == [leather.id, cotton.id]


@sync
async def test_page_tolerates_a_search_recorded_before_rank_context():
    old = LastSearch(query="coat", filters=CatalogFilters(country="GB"), cursor="c1")
    catalog = FakeCatalog(pages=[_page(_product(1), _product(2))])
    found = await FindProducts(catalog).page(old, "c1")
    assert isinstance(found, Results)
    assert [i.product_id for i in found.items] == [
        "gid://shopify/p/test-1",
        "gid://shopify/p/test-2",
    ]


@sync
async def test_more_keeps_the_last_rank_context():
    catalog = FakeCatalog(
        pages=[_page(_titled(1, "Jacket"), cursor="c1"), _page(_titled(2, "Jacket"))]
    )
    finder = FindProducts(catalog)
    first = await finder(
        GarmentRequest(description="jacket"),
        _styled(("material", "leather", "like")),
        None,
    )
    assert isinstance(first, Results)
    more = await finder(
        GarmentRequest(description="", more=True), _profile(), first.search
    )
    assert isinstance(more, Results)
    assert more.search.rank_context == first.search.rank_context


# --- exclusions stay consistent (review fix round 1) ---


@sync
async def test_a_blended_term_never_contradicts_the_requests_exclusion():
    catalog = FakeCatalog(pages=[_page(_titled(1, "Jacket"))])
    await FindProducts(catalog)(
        GarmentRequest(
            description="jacket",
            exclusions=(ClothingKey(category="material", value="leather"),),
        ),
        _styled(("material", "leather", "like")),
        None,
    )
    assert catalog.searches[0][0] == "jacket"


def _two_colours(n: int, *colours: str, ok=(True, True)) -> CatalogProduct:
    pid = f"gid://shopify/p/test-{n}"
    return CatalogProduct(
        id=pid,
        title="Cotton jacket",
        image_url=None,
        variants=tuple(
            CatalogVariant(
                id=f"{pid}/v{i}",
                title="M",
                price=Decimal(40),
                currency="GBP",
                available=available,
                seller="Test shop",
                url="https://example.test/p",
                options={"Size": "M", "Color": colour},
            )
            for i, (colour, available) in enumerate(zip(colours, ok, strict=True))
        ),
    )


@sync
async def test_an_acceptable_available_sibling_is_chosen_over_an_excluded_variant():
    product = _two_colours(1, "Black", "Navy")
    catalog = FakeCatalog(pages=[_page(product)])
    found = await FindProducts(catalog)(
        GarmentRequest(
            description="jacket",
            exclusions=(ClothingKey(category="colour", value="black"),),
        ),
        _profile(),
        None,
    )
    assert isinstance(found, Results)
    assert found.items[0].variant_id == f"{product.id}/v1"
    assert not found.reasons[0].excluded


@sync
async def test_a_product_whose_every_variant_conflicts_is_removed():
    excluded = _two_colours(1, "Black", "Black")
    kept = _two_colours(2, "Navy", "Navy")
    catalog = FakeCatalog(pages=[_page(excluded, kept)])
    found = await FindProducts(catalog)(
        GarmentRequest(
            description="jacket",
            exclusions=(ClothingKey(category="colour", value="black"),),
        ),
        _profile(),
        None,
    )
    assert isinstance(found, Results)
    assert [i.product_id for i in found.items] == [kept.id]


@sync
async def test_an_all_excluded_page_reads_the_next_page():
    catalog = FakeCatalog(
        pages=[
            _page(_titled(1, "Leather jacket"), cursor="c1"),
            _page(_titled(2, "Jacket"), cursor="c2"),
        ]
    )
    found = await FindProducts(catalog)(
        GarmentRequest(
            description="jacket",
            exclusions=(ClothingKey(category="material", value="leather"),),
        ),
        _profile(),
        None,
    )
    assert isinstance(found, Results)
    assert [i.product_id for i in found.items] == ["gid://shopify/p/test-2"]
    assert [cursor for _, _, cursor in catalog.searches] == [None, "c1"]
    assert found.search.cursor == "c2"


@sync
async def test_excluded_pages_stop_after_two_extra_calls_and_say_more_remain():
    catalog = FakeCatalog(
        pages=[_page(_titled(n, "Leather jacket"), cursor=f"c{n}") for n in range(1, 5)]
    )
    found = await FindProducts(catalog)(
        GarmentRequest(
            description="jacket",
            exclusions=(ClothingKey(category="material", value="leather"),),
        ),
        _profile(),
        None,
    )
    assert isinstance(found, NoResults)
    assert found.excluded_only
    assert found.search.cursor == "c3"
    assert [cursor for _, _, cursor in catalog.searches] == [None, "c1", "c2"]


@sync
async def test_an_all_excluded_last_page_is_plain_no_results():
    catalog = FakeCatalog(pages=[_page(_titled(1, "Leather jacket"))])
    found = await FindProducts(catalog)(
        GarmentRequest(
            description="jacket",
            exclusions=(ClothingKey(category="material", value="leather"),),
        ),
        _profile(),
        None,
    )
    assert isinstance(found, NoResults)
    assert not found.excluded_only
    assert len(catalog.searches) == 1


# --- a direct page of a recorded search: bounded provider calls (Task 6 fix) ---


def _leather_excluded(cursor: str) -> LastSearch:
    return LastSearch(
        query="jacket",
        filters=CatalogFilters(country="GB"),
        cursor=cursor,
        request=GarmentRequest(
            description="jacket",
            exclusions=(ClothingKey(category="material", value="leather"),),
        ),
    )


class _ExpiredCursor(FakeCatalog):
    """Refuses every cursor; a first page is all excluded, with more behind it."""

    async def search(self, query, filters, cursor=None):
        self.searches.append((query, filters, cursor))
        if cursor is not None:
            raise UpstreamError("expired cursor")
        return _page(_titled(1, "Leather jacket"), cursor="r1")


@sync
async def test_a_stale_page_makes_two_calls_and_never_reads_past_the_restart():
    catalog = _ExpiredCursor()

    found = await FindProducts(catalog).page(_leather_excluded("old"), "old")

    # the cursor call and the restart: the restart is not read past, since the
    # caller replaces its pages with that first batch
    assert [cursor for _, _, cursor in catalog.searches] == ["old", None]
    assert isinstance(found, NoResults)
    assert found.fresh_restart
    assert found.search.cursor == "r1"


@sync
async def test_an_all_excluded_page_makes_one_call_and_keeps_its_cursor():
    catalog = FakeCatalog(
        pages=[_page(_titled(n, "Leather jacket"), cursor=f"c{n}") for n in range(1, 5)]
    )

    found = await FindProducts(catalog).page(_leather_excluded("c0"), "c0")

    # one provider call per page: the empty batch carries its cursor, so the
    # client pages on by itself
    assert [cursor for _, _, cursor in catalog.searches] == ["c0"]
    assert isinstance(found, NoResults)
    assert found.excluded_only and not found.fresh_restart
    assert found.search.cursor == "c1"


@sync
async def test_a_chat_more_still_reads_past_an_all_excluded_page():
    catalog = FakeCatalog(
        pages=[_page(_titled(n, "Leather jacket"), cursor=f"c{n}") for n in range(1, 5)]
    )

    await FindProducts(catalog)(
        GarmentRequest(description="", more=True), _profile(), _leather_excluded("c0")
    )

    # the asked-for batch, then EXCLUDED_PAGE_RETRIES (2) more
    assert [cursor for _, _, cursor in catalog.searches] == ["c0", "c1", "c2"]


@sync
async def test_a_chat_search_still_reads_past_an_all_excluded_restart():
    catalog = _ExpiredCursor()
    last = _leather_excluded("old")

    await FindProducts(catalog)(
        GarmentRequest(description="", more=True), _profile(), last
    )

    # the chat's own "more" keeps today's behaviour: restart, then read on
    assert [cursor for _, _, cursor in catalog.searches][:2] == ["old", None]
    assert len(catalog.searches) == 3
