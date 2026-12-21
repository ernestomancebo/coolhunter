"""Direct pages of a recorded catalog search: owned, pinned, bounded, no model."""

import asyncio
import json
from decimal import Decimal

import pytest
from coolhunter_api.application.find_products import (
    FindProducts,
    LastSearch,
    NoResults,
    Results,
    read_search,
    search_record,
)
from coolhunter_api.application.ports import ConversationMessage
from coolhunter_api.application.product_search_pages import (
    MAX_CURSOR,
    ProductSearchPage,
    ProductSearchPages,
    StaleSearchPage,
    is_cursor,
    is_search_id,
    legacy_search_id,
)
from coolhunter_api.domain.catalog import (
    CatalogFilters,
    CatalogPage,
    CatalogProduct,
    CatalogVariant,
    GarmentRequest,
    ProductRef,
)
from coolhunter_api.domain.garment_style_match import (
    PALETTE_REASON,
    GarmentRankContext,
    RankPreference,
    StyleMatch,
)
from coolhunter_api.domain.garment_vocabulary import ClothingKey
from coolhunter_api.domain.profile import ColourFact, Profile, Season
from coolhunter_api.platform.errors import (
    CatalogBusy,
    ConversationNotFound,
    SearchNotFound,
    StalePage,
    UpstreamError,
)
from coolhunter_api.testing import (
    NOW,
    OTHER_USER,
    USER,
    FakeCatalog,
    InMemoryConversationHistory,
    InMemoryProfileStore,
)

JACKET_FILTERS = CatalogFilters(country="US", sizes=("M",), colours=("black",))
SHOES_FILTERS = CatalogFilters(
    country="US", max_price=Decimal(90), currency="USD", gender="Female"
)
LEATHER = GarmentRankContext(
    preferences=(
        RankPreference(
            category="material", value="leather", polarity="like", source="quiz"
        ),
    ),
    mode="style",
)


def _product(pid, title="Black jacket", colour="Black", size="M"):
    gid = f"gid://shopify/p/{pid}"
    return CatalogProduct(
        id=gid,
        title=title,
        image_url=None,
        variants=(
            CatalogVariant(
                id=f"{gid}/v1",
                title=f"{size} / {colour}",
                price=Decimal("99.00"),
                currency="USD",
                available=True,
                seller="Shop X",
                url="https://example.test/p",
                options={"Size": size, "Color": colour},
            ),
        ),
    )


def _ref(pid):
    gid = f"gid://shopify/p/{pid}"
    return ProductRef(product_id=gid, variant_id=f"{gid}/v1")


def _results(query, filters, cursor, n, context=None, request=None):
    refs = tuple(_ref(f"{query.replace(' ', '-')}-{i}") for i in range(n))
    return Results(
        search=LastSearch(
            query=query,
            filters=filters,
            cursor=cursor,
            request=request or GarmentRequest(description=query),
            rank_context=context or GarmentRankContext(),
        ),
        items=refs,
        shown=(),
        fresh_restart=False,
        reasons=tuple(
            StyleMatch(
                score=1.0,
                reasons=("leather",),
                unverified=("silhouette",),
                excluded=False,
            )
            for _ in refs
        ),
    )


def _part(found, search_id, title="search"):
    return {"type": "data-products", "data": search_record(found, search_id, title)}


class Rig:
    def __init__(self, pages=(), catalog=None):
        self.conversations = InMemoryConversationHistory()
        self.profiles = InMemoryProfileStore()
        self.catalog = catalog or FakeCatalog(pages)
        self.pages = ProductSearchPages(
            self.conversations, self.profiles, FindProducts(self.catalog)
        )
        self.conversation = asyncio.run(
            self.conversations.create_conversation(USER, NOW)
        ).id
        jacket = _results("black jacket", JACKET_FILTERS, "next-jackets", 3, LEATHER)
        shoes = _results("flat shoes", SHOES_FILTERS, "next-shoes", 2)
        self.append(
            "a1", (_part(jacket, "jacket-search"), _part(shoes, "shoes-search"))
        )

    def append(self, message_id, parts, text="Here you go."):
        asyncio.run(
            self.conversations.append_message(
                USER,
                self.conversation,
                ConversationMessage(
                    id=message_id,
                    role="assistant",
                    text=text,
                    parts=parts,
                    created_at=NOW,
                ),
            )
        )

    def page(self, search_id, cursor, user=USER, conversation=None):
        return asyncio.run(
            self.pages(user, conversation or self.conversation, search_id, cursor)
        )

    def messages(self):
        return asyncio.run(self.conversations.load_messages(USER, self.conversation))


def test_a_page_continues_the_recorded_search_and_ranks_by_its_context():
    leather = _product("j-1", title="Black leather jacket")
    plain = _product("j-2", title="Black cotton jacket")
    rig = Rig([CatalogPage(products=(plain, leather), cursor="third-jackets")])

    page = rig.page("jacket-search", "next-jackets")

    assert rig.catalog.searches[-1] == ("black jacket", JACKET_FILTERS, "next-jackets")
    # the recorded leather preference ranks the leather one first
    assert page.items == (_ref("j-1"), _ref("j-2"))
    assert len(page.matches) == 2
    assert "Leather" in page.matches[0].reasons
    assert page.next_cursor == "third-jackets"
    # one bounded provider query, nothing written to the conversation
    assert len(rig.catalog.searches) == 1
    assert [m.id for m in rig.messages()] == ["a1"]


def test_the_other_recorded_search_keeps_its_own_query_and_filters():
    rig = Rig([CatalogPage(products=(_product("s-1"),), cursor=None)])

    page = rig.page("shoes-search", "next-shoes")

    assert rig.catalog.searches == [("flat shoes", SHOES_FILTERS, "next-shoes")]
    assert page.next_cursor is None


def test_another_user_cannot_page_the_conversation():
    rig = Rig([CatalogPage(products=(_product("j-1"),), cursor=None)])

    with pytest.raises(ConversationNotFound):
        rig.page("jacket-search", "next-jackets", user=OTHER_USER)
    assert rig.catalog.searches == []


def test_a_deleted_conversation_takes_its_references_with_it():
    rig = Rig([CatalogPage(products=(_product("j-1"),), cursor=None)])
    asyncio.run(rig.conversations.delete_conversation(USER, rig.conversation))

    with pytest.raises(ConversationNotFound):
        rig.page("jacket-search", "next-jackets")
    with pytest.raises(ConversationNotFound):
        rig.page("jacket-search", "next-jackets", conversation="conversation-99")
    assert rig.catalog.searches == []


def test_an_unknown_search_id_is_not_found():
    rig = Rig()

    for search_id in ("nope", "a1.9", "a1.0x", "missing.1"):
        with pytest.raises(SearchNotFound):
            rig.page(search_id, "next-jackets")
    assert rig.catalog.searches == []


def test_a_malformed_cursor_is_refused_before_the_provider():
    assert is_cursor("next-jackets")
    assert is_cursor("x" * MAX_CURSOR)
    for bad in ("", "x" * (MAX_CURSOR + 1), "a\nb", "a\x00b", 7, None):
        assert not is_cursor(bad)
    rig = Rig()

    with pytest.raises(ValueError):
        rig.page("jacket-search", "x" * (MAX_CURSOR + 1))
    assert rig.catalog.searches == []


def test_an_exhausted_search_or_a_missing_cursor_never_calls_the_provider():
    rig = Rig()
    done = _results("wool coat", JACKET_FILTERS, None, 2)
    rig.append("a2", (_part(done, "coat-search"),))

    assert rig.page("coat-search", "anything") == ProductSearchPage((), (), None)
    assert rig.page("jacket-search", None) == ProductSearchPage((), (), None)
    assert rig.catalog.searches == []


def test_an_empty_next_batch_is_the_end():
    rig = Rig([CatalogPage(products=(), cursor=None)])

    page = rig.page("jacket-search", "next-jackets")

    assert page == ProductSearchPage(items=(), matches=(), next_cursor=None)


def test_a_busy_provider_is_busy_and_a_down_one_is_unavailable():
    class Failing(FakeCatalog):
        def __init__(self, error):
            super().__init__()
            self.error = error

        async def search(self, query, filters, cursor=None):
            self.searches.append((query, filters, cursor))
            raise self.error

    busy = Rig(catalog=Failing(CatalogBusy("busy")))
    with pytest.raises(CatalogBusy):
        busy.page("jacket-search", "next-jackets")

    down = Rig(catalog=Failing(UpstreamError("down")))
    with pytest.raises(UpstreamError):
        down.page("jacket-search", "next-jackets")
    # the restart is the existing bounded behaviour: at most one more call
    assert len(down.catalog.searches) == 2


def test_an_expired_cursor_is_a_stale_page_carrying_the_restarted_batch():
    class Expiring(FakeCatalog):
        async def search(self, query, filters, cursor=None):
            self.searches.append((query, filters, cursor))
            if cursor is not None:
                raise UpstreamError("expired cursor")
            return CatalogPage(products=(_product("first-1"),), cursor="c2")

    rig = Rig(catalog=Expiring())

    with pytest.raises(StaleSearchPage) as stale:
        rig.page("jacket-search", "next-jackets")
    # the restarted first batch rides with the stale answer, never as a next page
    assert isinstance(stale.value, StalePage)
    assert stale.value.restart.items == (_ref("first-1"),)
    assert len(stale.value.restart.matches) == 1
    assert stale.value.restart.next_cursor == "c2"
    assert len(rig.catalog.searches) == 2

    class ExpiringEmpty(Expiring):
        async def search(self, query, filters, cursor=None):
            if cursor is None:
                self.searches.append((query, filters, cursor))
                return CatalogPage(products=(), cursor=None)
            return await super().search(query, filters, cursor)

    with pytest.raises(StaleSearchPage) as empty:
        Rig(catalog=ExpiringEmpty()).page("jacket-search", "next-jackets")
    assert empty.value.restart == ProductSearchPage((), (), None)


def test_a_stale_page_whose_restart_is_all_excluded_makes_two_calls():
    class Expiring(FakeCatalog):
        async def search(self, query, filters, cursor=None):
            self.searches.append((query, filters, cursor))
            if cursor is not None:
                raise UpstreamError("expired cursor")
            # leather is ruled out by the recorded search, and more remain
            return CatalogPage(
                products=(_product("l-1", title="Black leather jacket"),),
                cursor="r1",
            )

    rig = Rig(catalog=Expiring())
    ruled_out = _results(
        "black jacket",
        JACKET_FILTERS,
        "next",
        1,
        request=GarmentRequest(
            description="black jacket",
            exclusions=(ClothingKey(category="material", value="leather"),),
        ),
    )
    rig.append("a2", (_part(ruled_out, "ruled-out"),))

    with pytest.raises(StaleSearchPage) as stale:
        rig.page("ruled-out", "next")
    assert [c for _, _, c in rig.catalog.searches] == ["next", None]
    # nothing to show yet, but the restarted search goes on from its cursor
    assert stale.value.restart == ProductSearchPage((), (), "r1")


def test_an_all_excluded_page_is_one_call_and_an_empty_batch_with_its_cursor():
    rig = Rig(
        catalog=FakeCatalog(
            pages=[
                CatalogPage(
                    products=(_product(f"l-{n}", title="Black leather jacket"),),
                    cursor=f"c{n}",
                )
                for n in range(1, 4)
            ]
        )
    )
    ruled_out = _results(
        "black jacket",
        JACKET_FILTERS,
        "next",
        1,
        request=GarmentRequest(
            description="black jacket",
            exclusions=(ClothingKey(category="material", value="leather"),),
        ),
    )
    rig.append("a2", (_part(ruled_out, "ruled-out"),))

    page = rig.page("ruled-out", "next")

    # exactly one provider call; the client pages on from the cursor
    assert [c for _, _, c in rig.catalog.searches] == ["next"]
    assert page == ProductSearchPage((), (), "c1")


def test_a_search_id_of_one_conversation_is_not_found_in_another():
    rig = Rig([CatalogPage(products=(_product("j-1"),), cursor=None)])
    other = asyncio.run(rig.conversations.create_conversation(USER, NOW)).id

    with pytest.raises(SearchNotFound):
        rig.page("jacket-search", "next-jackets", conversation=other)
    assert rig.catalog.searches == []


def test_an_old_search_keeps_its_criteria_after_a_newer_search_changed_them():
    rig = Rig([CatalogPage(products=(_product("j-1"),), cursor=None)])
    newer = _results(
        "red jacket", CatalogFilters(country="GB", sizes=("L",)), "newer", 1
    )
    rig.append("a2", (_part(newer, "newer-search"),))
    # the shopper's saved profile changed too: the recorded context still ranks
    asyncio.run(
        rig.profiles.save(
            USER,
            Profile(colour=ColourFact(season=Season.DEEP_WINTER, confirmed_at=NOW)),
        )
    )

    rig.page("jacket-search", "next-jackets")

    assert rig.catalog.searches == [("black jacket", JACKET_FILTERS, "next-jackets")]


def test_a_legacy_part_is_addressed_by_message_and_part_index():
    rig = Rig([CatalogPage(products=(_product("old-1"),), cursor="old-3")])
    legacy = {
        "type": "data-products",
        "data": {
            "query": "old coat",
            "filters": JACKET_FILTERS.model_dump(mode="json"),
            "cursor": "old-2",
            "items": [],
        },
    }
    profile = {"type": "data-profile", "data": {"summary": ""}}
    rig.append("legacy-1", (profile, legacy))
    message = rig.messages()[-1]
    # the index is the part's place in the message as the history serves it
    search_id = legacy_search_id(message, 1)
    assert search_id == "legacy-1.2"
    assert is_search_id(search_id)

    page = rig.page(search_id, "old-2")

    assert rig.catalog.searches == [("old coat", JACKET_FILTERS, "old-2")]
    assert page.items == (_ref("old-1"),)
    assert page.next_cursor == "old-3"
    # the profile part is not a search, and a part with its own id is not legacy
    with pytest.raises(SearchNotFound):
        rig.page(legacy_search_id(message, 0), "old-2")
    with pytest.raises(SearchNotFound):
        rig.page(legacy_search_id(rig.messages()[0], 0), "next-jackets")


def test_a_legacy_part_ranks_by_the_current_season_as_its_fallback():
    rig = Rig(
        [
            CatalogPage(
                products=(
                    _product("old-1", title="Mustard coat", colour="Mustard"),
                    _product("old-2", title="Black coat", colour="Black"),
                ),
                cursor=None,
            )
        ]
    )
    asyncio.run(
        rig.profiles.save(
            USER,
            Profile(colour=ColourFact(season=Season.DEEP_WINTER, confirmed_at=NOW)),
        )
    )
    legacy = {
        "type": "data-products",
        "data": {
            "query": "coat",
            "filters": {"country": "US"},
            "cursor": "old-2",
            "items": [],
        },
    }
    rig.append("legacy-1", (legacy,), text="")

    page = rig.page("legacy-1.0", "old-2")

    assert page.items[0] == _ref("old-2")
    assert PALETTE_REASON in page.matches[0].reasons


def test_is_search_id():
    for good in ("0f" * 16, "msg_1-a.0", "m.12"):
        assert is_search_id(good)
    for bad in ("", "a/b", "../x", "a.b", "a.", ".1", "x" * 201, "a.12345"):
        assert not is_search_id(bad)


def test_the_record_holds_refs_reasons_and_criteria_but_no_catalog_details():
    request = GarmentRequest(description="black jacket", colour="black")
    found = _results("black jacket", JACKET_FILTERS, "c2", 24, LEATHER, request=request)

    data = search_record(found, "s-1", "black jacket")

    assert set(data) == {
        "search_id",
        "search_title",
        "query",
        "filters",
        "cursor",
        "items",
        "matches",
        "request",
        "rank_context",
    }
    assert len(data["items"]) == len(data["matches"]) == 24
    assert data["matches"][0] == {"reasons": ["leather"], "unverified": ["silhouette"]}
    # compact: well under the 1 MiB body cap, and one card lookup takes every id
    assert len(json.dumps(data)) < 16 * 1024
    for word in (
        "Shop X",
        "99.00",
        "example.test",
        '"title"',
        '"price"',
        '"seller"',
        '"url"',
    ):
        assert word not in json.dumps(data)
    assert read_search(data) == found.search


def test_a_record_without_results_has_no_items_and_old_records_still_read():
    nothing = NoResults(
        search=LastSearch(query="wool coat", filters=JACKET_FILTERS, cursor=None)
    )

    data = search_record(nothing, "s-2", "wool coat")

    assert data["items"] == [] and data["matches"] == []
    assert read_search(data) == nothing.search
    old = {"query": "x", "filters": {"country": "US"}, "cursor": None, "items": []}
    assert read_search(old) == LastSearch(
        query="x", filters=CatalogFilters(country="US"), cursor=None
    )
    assert read_search({"query": 1}) is None
    assert read_search("nonsense") is None


def test_a_search_stored_with_a_department_or_a_direct_rank_context_still_pages():
    """Parts recorded before direct preferences were dropped no longer validate
    their request or rank context; they still load and page, with a rank context
    rebuilt from the current season."""
    rig = Rig([CatalogPage(products=(_product("old-1"),), cursor="old-3")])
    recorded = {
        "type": "data-products",
        "data": {
            "query": "old coat",
            "filters": JACKET_FILTERS.model_dump(mode="json"),
            "cursor": "old-2",
            "items": [],
            "request": {"description": "old coat", "department": "womens"},
            "rank_context": {
                "preferences": [
                    {
                        "category": "material",
                        "value": "leather",
                        "polarity": "exclude",
                        "source": "direct",
                    }
                ],
                "mode": "style",
            },
        },
    }
    rig.append("old-direct", (recorded,))
    search = read_search(recorded["data"])
    assert search is not None and search.request is None
    assert search.rank_context is None

    message = rig.messages()[-1]
    page = rig.page(legacy_search_id(message, 0), "old-2")

    assert rig.catalog.searches == [("old coat", JACKET_FILTERS, "old-2")]
    assert page.items == (_ref("old-1"),)
    assert page.next_cursor == "old-3"
