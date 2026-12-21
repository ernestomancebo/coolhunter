"""The personalized clothing search end to end: one scripted conversation through the
real shopper graph and agent, with fakes for the model, the catalog and the stores.

No profile at first: the shopper asks where to ship, saves Canada with CAD as its
default currency and searches in CAD; then asks the size for the garment's class and
takes "medium" as the shopper's own; a price cap with a colour refines the search and
ranks the asked colour first; a gift search keeps nothing personal; and
an older search is reopened and paged through the direct pages service, which asks
the provider once and never the model.
"""

import asyncio
import re
from decimal import Decimal

from coolhunter_api.application.colour_study import ColourStudyFlow
from coolhunter_api.application.facts import FactsTurn
from coolhunter_api.application.find_products import FindProducts
from coolhunter_api.application.forget_me import ForgetMe
from coolhunter_api.application.product_search_pages import ProductSearchPages
from coolhunter_api.domain.catalog import (
    CatalogFilters,
    CatalogPage,
    CatalogProduct,
    CatalogVariant,
    ProductRef,
)
from coolhunter_api.entrypoints.shopper_graph import (
    ShopperDeps,
    build_shopper_graph,
    run_turn,
)
from coolhunter_api.infrastructure.shopper_agent import LangGraphShopperAgent
from coolhunter_api.testing import (
    NOW,
    OWNER,
    USER,
    FakeCatalog,
    FakeClock,
    FakeFaceAnalyser,
    FakeSelfieInbox,
    InMemoryColourStudyStore,
    InMemoryConversationBlobs,
    InMemoryConversationHistory,
    InMemoryHuntStore,
    InMemoryProfileStore,
    ScriptedClassifier,
    ScriptedIntentReader,
    ScriptedStylist,
)
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver


class ScriptedModel(GenericFakeChatModel):
    """The model's answers in order, counting every call made to it."""

    calls: int = 0

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, *args, **kwargs):
        self.calls += 1
        return super()._generate(*args, **kwargs)


def _tool(name, **args):
    return (name, args)


def _answers(steps):
    for i, step in enumerate(steps):
        if isinstance(step, str):
            yield AIMessage(step)
        else:
            yield AIMessage(
                "",
                tool_calls=[
                    {
                        "name": step[0],
                        "args": step[1],
                        "id": f"c{i}",
                        "type": "tool_call",
                    }
                ],
            )


def _jacket(n, colour, size="M"):
    pid = f"gid://shopify/p/jacket-{n}"
    return CatalogProduct(
        id=pid,
        title=f"{colour} leather jacket {n}",
        image_url=None,
        variants=(
            CatalogVariant(
                id=f"{pid}/v1",
                title=f"{size} / {colour}",
                price=Decimal("250.00"),
                currency="CAD",
                available=True,
                seller="Shop X",
                url="https://example.test/p",
                options={"Size": size, "Color": colour},
            ),
        ),
    )


def _page(*jackets, cursor):
    return CatalogPage(products=tuple(jackets), cursor=cursor)


def _ref(n):
    pid = f"gid://shopify/p/jacket-{n}"
    return {"product_id": pid, "variant_id": f"{pid}/v1"}


def _search_part(result):
    parts = [p for p in result.parts if p["type"] == "data-products"]
    assert len(parts) == 1, [p["type"] for p in result.parts]
    return parts[0]["data"]


def _profile_parts(result):
    return [p for p in result.parts if p["type"] == "data-profile"]


ASK_COUNTRY = "Which country should it ship to?"
ASK_SIZE = "Here are some that ship to Canada. What size do you wear in jackets?"
TAILORED = "These are in your size."
CAPPED = "These stay under 300 CAD."
GIFT = "Here are some wool scarves for your dad."

SCRIPT = [
    # turn 1: nothing known, so the search needs a country first
    _tool("search_garment", description="leather jacket", garment_class="outer"),
    ASK_COUNTRY,
    # turn 2: the answer is saved, and the search runs again by itself
    _tool(
        "save_profile_facts",
        facts={"country": "CA"},
        evidence=[{"field": "country", "literal_text": "Canada"}],
    ),
    ASK_SIZE,
    # turn 3: a size for the class asked about
    _tool(
        "save_profile_facts",
        facts={"sizes": [{"garment_class": "outer", "value": "M"}]},
        evidence=[{"field": "size", "literal_text": "medium"}],
    ),
    TAILORED,
    # turn 4: a price cap and a colour refine the same garment search
    _tool(
        "search_garment",
        description="leather jacket",
        garment_class="outer",
        colour="black",
        max_price=300,
        currency="CAD",
    ),
    CAPPED,
    # turn 5: a gift, kept to the search
    _tool(
        "search_garment",
        description="wool scarf",
        garment_class="scarf/tie",
        size="L",
        for_someone_else=True,
    ),
    GIFT,
]


class Scenario:
    def __init__(self, pages):
        self.catalog = FakeCatalog(pages)
        self.profiles = InMemoryProfileStore()
        self.conversations = InMemoryConversationHistory()
        self.model = ScriptedModel(messages=_answers(SCRIPT))
        clock = FakeClock(NOW)
        studies = InMemoryColourStudyStore()
        inbox = FakeSelfieInbox()
        classifier = ScriptedClassifier()
        find = FindProducts(self.catalog)
        self.deps = ShopperDeps(
            intents=ScriptedIntentReader(()),
            facts=FactsTurn(self.profiles, ScriptedStylist(), clock),
            study=ColourStudyFlow(
                studies, self.profiles, inbox, FakeFaceAnalyser(), clock, classifier
            ),
            forget_me=ForgetMe(
                self.profiles,
                self.conversations,
                studies,
                InMemoryConversationBlobs(),
                inbox,
            ),
            conversations=self.conversations,
            studies=studies,
            profiles=self.profiles,
            inbox=inbox,
            classifier=classifier,
            find_products=find,
            catalog_enabled=True,
            agent=LangGraphShopperAgent(
                chat=lambda: self.model,
                profiles=self.profiles,
                hunts=InMemoryHuntStore(),
                clock=clock,
                checkpointer=InMemorySaver(),
                find_products=find,
                prompt="test shopper",
            ),
        )
        # the direct pages service, as the API wires it: no agent, no model
        self.pages = ProductSearchPages(self.conversations, self.profiles, find)
        self.graph = build_shopper_graph()
        self.conversation_id = asyncio.run(
            self.conversations.create_conversation(USER, NOW)
        ).id

    def turn(self, text):
        return asyncio.run(
            run_turn(
                self.graph,
                self.deps,
                user_key=USER,
                owner=OWNER,
                conversation_id=self.conversation_id,
                text=text,
                selfie=None,
                now=NOW,
            )
        )

    def page(self, search_id, cursor):
        return asyncio.run(self.pages(USER, self.conversation_id, search_id, cursor))

    def profile(self):
        return asyncio.run(self.profiles.load(USER))


def test_a_personalized_clothing_search_from_an_empty_profile_to_a_reopened_page():
    pages = [
        # turn 2: the first search, shipped to Canada in CAD
        _page(_jacket(1, "Brown"), _jacket(2, "Black"), cursor="first-2"),
        # turn 3: the same search in the saved size
        _page(_jacket(3, "Brown"), _jacket(4, "Black"), cursor="sized-2"),
        # turn 4: black asked: black ranks first
        _page(
            _jacket(5, "Brown"),
            _jacket(6, "Black"),
            _jacket(7, "Navy"),
            _jacket(8, "Black"),
            cursor="capped-2",
        ),
        # turn 5: the gift
        _page(_jacket(10, "Grey"), cursor=None),
        # the reopened first search's next batch, through the pages service
        _page(_jacket(11, "Black"), _jacket(12, "Tan"), cursor="first-3"),
    ]
    scenario = Scenario(pages)
    catalog = scenario.catalog

    # turn 1: no profile, so the country is asked before any catalog call
    first = scenario.turn("I'm looking for a leather jacket")
    assert first.text == ASK_COUNTRY
    assert not [p for p in first.parts if p["type"] == "data-products"]
    assert catalog.searches == []

    # turn 2: Canada is saved with CAD as its default, and the search runs in CAD
    second = scenario.turn("Canada")
    assert second.text == ASK_SIZE
    assert _profile_parts(second)
    profile = scenario.profile()
    assert profile.country.code == "CA"
    assert profile.currency.code == "CAD"
    assert catalog.searches[-1] == (
        "leather jacket",
        CatalogFilters(country="CA", currency="CAD"),
        None,
    )
    opening = _search_part(second)
    assert opening["query"] == "leather jacket"
    assert opening["search_title"] == "leather jacket"
    assert opening["cursor"] == "first-2"
    # no taste known: provider order, no reasons
    assert opening["items"] == [_ref(1), _ref(2)]
    assert [m["reasons"] for m in opening["matches"]] == [[], []]

    # turn 3: "medium" for the jacket asked about, and the search runs in that size
    third = scenario.turn("medium")
    assert third.text == TAILORED
    [size] = scenario.profile().sizes_for("outer")
    assert size.value == "M"
    assert "clothing_preferences" not in scenario.profile().model_dump()
    assert catalog.searches[-1] == (
        "leather jacket",
        CatalogFilters(country="CA", currency="CAD", sizes=("M",)),
        None,
    )
    sized = _search_part(third)
    assert sized["items"] == [_ref(3), _ref(4)]
    assert sized["rank_context"]["preferences"] == []

    # turn 4: a price cap in the saved currency and a colour refine the same search
    fourth = scenario.turn("anything black under 300?")
    assert fourth.text == CAPPED
    assert catalog.searches[-1] == (
        "leather jacket",
        CatalogFilters(
            country="CA",
            max_price=Decimal(300),
            currency="CAD",
            sizes=("M",),
            colours=("black",),
        ),
        None,
    )
    capped = _search_part(fourth)
    # the requested colour first, provider order kept within each rank
    assert capped["items"] == [_ref(6), _ref(8), _ref(5), _ref(7)]
    assert capped["request"]["colour"] == "black"
    assert capped["request"]["scope"] == "self"

    # turn 5: a gift uses nothing personal and saves nothing
    before = scenario.profile()
    fifth = scenario.turn("find a wool scarf for my dad, he's a large")
    assert fifth.text == GIFT
    assert scenario.profile() == before
    assert catalog.searches[-1] == (
        "wool scarf",
        CatalogFilters(country="CA", currency="CAD", sizes=("L",)),
        None,
    )
    gift = _search_part(fifth)
    assert gift["request"]["scope"] == "other"
    assert gift["rank_context"]["preferences"] == []
    assert gift["matches"][0]["reasons"] == []

    # every search has its own generated id
    searches = [opening, sized, capped, gift]
    ids = [s["search_id"] for s in searches]
    assert all(re.fullmatch(r"[0-9a-f]{32}", i) for i in ids)
    assert len(set(ids)) == len(ids)
    assert scenario.model.calls == len(SCRIPT)

    # the first search reopened: its next batch through the pages service, with
    # the criteria it recorded (no size, no colour), one
    # provider call and no model call
    calls_before = len(catalog.searches)
    page = scenario.page(opening["search_id"], opening["cursor"])
    assert scenario.model.calls == len(SCRIPT)
    assert len(catalog.searches) == calls_before + 1
    assert catalog.searches[-1] == (
        "leather jacket",
        CatalogFilters(country="CA", currency="CAD"),
        "first-2",
    )
    assert page.items == (
        ProductRef(**_ref(11)),
        ProductRef(**_ref(12)),
    )
    # ranked by what the search recorded
    assert [m.reasons for m in page.matches] == [(), ()]
    assert page.next_cursor == "first-3"

    # paging wrote nothing to the conversation
    messages = asyncio.run(
        scenario.conversations.load_messages(USER, scenario.conversation_id)
    )
    assert len(messages) == 10
