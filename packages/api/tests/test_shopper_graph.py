import asyncio
import json
import re
from datetime import timedelta
from decimal import Decimal

import pytest
from coolhunter_api.application.colour_study import (
    ASK_JEWELLERY,
    ASK_SELFIE,
    ASK_TAN,
    NOT_CAUGHT,
    ColourStudyFlow,
)
from coolhunter_api.application.facts import (
    ASK_CURRENCY,
    CURRENCY_ANSWER,
    FactsTurn,
    offer_line,
)
from coolhunter_api.application.find_products import FindProducts, LastSearch
from coolhunter_api.application.forget_me import (
    CONFIRM_FORGET,
    FORGOTTEN,
    NOTHING_DELETED,
    ForgetMe,
)
from coolhunter_api.application.ports import (
    ClassifierFailed,
    ColourStudy,
    ConversationMessage,
    Intent,
    SearchAsk,
    ShopperReply,
    StatedBudget,
    StatedFacts,
    StatedSize,
)
from coolhunter_api.domain.catalog import (
    CatalogFilters,
    CatalogPage,
    CatalogProduct,
    CatalogVariant,
    GarmentRequest,
)
from coolhunter_api.domain.garment_style_match import (
    GarmentRankContext,
    RankPreference,
)
from coolhunter_api.domain.profile import (
    FACT_KINDS,
    PALETTES,
    ColourFact,
    CountryFact,
    MatchPreference,
    Profile,
    SizeFact,
)
from coolhunter_api.entrypoints.shopper_graph import (
    ASK_COUNTRY,
    ASK_WHAT,
    CATALOG_BUSY,
    COMING_SOON,
    EXHAUSTED,
    HELP,
    HELP_BEFORE_SEARCH,
    NONE_FOUND_PLAIN,
    NOT_UNDERSTOOD,
    OUTFIT_PHOTO_SOON,
    SEARCH_SOON,
    SEARCH_WORDS,
    ShopperDeps,
    TurnResult,
    build_shopper_graph,
    choose_route,
    last_search,
    run_turn,
)
from coolhunter_api.platform.errors import (
    CatalogBusy,
    ChatFailed,
    ConversationNotFound,
    UpstreamError,
)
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
    InMemoryProfileStore,
    ScriptedClassifier,
    ScriptedIntentReader,
    ScriptedStylist,
)

SELFIE = f"selfies/{OWNER}/0b7c.jpg"
MIXED = "I'm a size M in tops, keep it under 80"
MIXED_FACTS = StatedFacts(
    sizes=(StatedSize(garment_class="top", value="M"),),
    budget=StatedBudget(kind="max_price", max_price=Decimal(80), currency="EUR"),
)


class StubShopper:
    """The model-led shopper, answering with `reply`, or failing the test if asked."""

    def __init__(self, reply=None, prompt_version=None):
        self.reply, self.prompt_version = reply, prompt_version

    async def turn(self, user_key, text, now, last_search, conversation_id):
        if self.reply is None:
            raise AssertionError("the code gate answers, not the agent")
        if callable(self.reply):
            return self.reply(text)
        return self.reply


class Rig:
    def __init__(
        self,
        intents=(),
        router_error=None,
        studies=None,
        conversations=None,
        classifier=None,
        catalog=None,
        catalog_enabled=None,
        shopper=None,
    ):
        self.profiles = InMemoryProfileStore()
        self.conversations = conversations or InMemoryConversationHistory()
        self.studies = studies or InMemoryColourStudyStore()
        self.blobs = InMemoryConversationBlobs()
        self.inbox = FakeSelfieInbox()
        self.analyser = FakeFaceAnalyser()
        self.router = ScriptedIntentReader(intents, error=router_error)
        self.agent = ScriptedStylist()
        self.classifier = classifier or ScriptedClassifier()
        clock = FakeClock(NOW)
        self.deps = ShopperDeps(
            intents=self.router,
            facts=FactsTurn(self.profiles, self.agent, clock),
            study=ColourStudyFlow(
                self.studies,
                self.profiles,
                self.inbox,
                self.analyser,
                clock,
                self.classifier,
            ),
            forget_me=ForgetMe(
                self.profiles, self.conversations, self.studies, self.blobs, self.inbox
            ),
            conversations=self.conversations,
            studies=self.studies,
            profiles=self.profiles,
            inbox=self.inbox,
            classifier=self.classifier,
            find_products=None if catalog is None else FindProducts(catalog),
            catalog_enabled=(
                catalog is not None if catalog_enabled is None else catalog_enabled
            ),
            agent=shopper,
        )
        self.catalog = catalog
        self.graph = build_shopper_graph()
        self.conversation_id = asyncio.run(
            self.conversations.create_conversation(USER, NOW)
        ).id

    def turn(self, text, selfie=None, conversation_id=None, now=NOW) -> TurnResult:
        return asyncio.run(
            run_turn(
                self.graph,
                self.deps,
                user_key=USER,
                owner=OWNER,
                conversation_id=conversation_id or self.conversation_id,
                text=text,
                selfie=selfie,
                now=now,
            )
        )

    def messages(self):
        return asyncio.run(self.conversations.load_messages(USER, self.conversation_id))

    def profile(self):
        return asyncio.run(self.profiles.load(USER))

    def study(self):
        return asyncio.run(self.studies.load(USER))

    def put_study(self, step):
        asyncio.run(
            self.deps.study.start(USER)
            if step == "awaiting_selfie"
            else self._advance(step)
        )

    async def _advance(self, step):
        await self.deps.study.start(USER)
        await self.deps.study.selfie(USER, SELFIE, OWNER)
        if step in ("q_tan", "playback"):
            await self.deps.study.answer(USER, "gold")
        if step == "playback":
            await self.deps.study.answer(USER, "tans")
        self.inbox.takes.clear()
        self.inbox.deleted.clear()
        self.analyser.calls.clear()


def _parts(result, kind):
    return [p for p in result.parts if p["type"] == kind]


class _Gauge:
    """How many store calls are in flight at once."""

    def __init__(self):
        self.inflight = 0
        self.peak = 0

    async def call(self, result):
        self.inflight += 1
        self.peak = max(self.peak, self.inflight)
        await asyncio.sleep(0.01)
        self.inflight -= 1
        return result


class _OverlapConversations(InMemoryConversationHistory):
    def __init__(self, gauge):
        super().__init__()
        self._gauge = gauge

    async def load_messages(self, *args):
        return await self._gauge.call(await super().load_messages(*args))

    async def append_message(self, *args):
        return await self._gauge.call(await super().append_message(*args))


class _OverlapStudies(InMemoryColourStudyStore):
    def __init__(self, gauge):
        super().__init__()
        self._gauge = gauge

    async def load(self, *args):
        return await self._gauge.call(await super().load(*args))


def test_a_turn_listens_with_its_store_calls_in_flight_together():
    # each database call is several round trips, so the four of `listen` must not queue
    gauge = _Gauge()
    rig = Rig(
        [Intent(kind="help")],
        conversations=_OverlapConversations(gauge),
        studies=_OverlapStudies(gauge),
    )

    rig.turn("hi")

    assert gauge.peak >= 3
    assert [m.role for m in rig.messages()] == ["user", "assistant"]


# --- routing, as a pure rule ------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "step", "has_image", "route"),
    [
        ("help", None, False, "help"),
        ("profile", None, False, "stylist"),
        ("find", None, False, "coming_soon"),
        ("pick", None, False, "coming_soon"),
        ("revise", None, False, "coming_soon"),
        ("correction", None, False, "coming_soon"),
        ("forget", None, False, "forget"),
        ("colour_study", None, False, "colorist"),
        # an image is a selfie only while the study awaits one
        ("find", "awaiting_selfie", True, "colorist"),
        ("colour_study", None, True, "coming_soon"),
        ("colour_study", "q_tan", True, "coming_soon"),
        # with no study label, text is routed as read, even mid-study
        ("find", "q_tan", False, "coming_soon"),
        ("help", "q_tan", False, "help"),
        ("forget", "playback", False, "forget"),
        ("colour_study", "q_jewellery", False, "colorist"),
        # awaiting a selfie, text is routed as usual
        ("find", "awaiting_selfie", False, "coming_soon"),
        ("colour_study", "awaiting_selfie", False, "colorist"),
    ],
)
def test_choose_route(kind, step, has_image, route):
    assert choose_route(Intent(kind=kind), step, has_image) == route


@pytest.mark.parametrize(
    ("kind", "step", "choice", "route"),
    [
        # an answer to a study question goes to the study, whatever the router read
        ("profile", "q_jewellery", "gold", "colorist"),
        ("find", "q_tan", "burns", "colorist"),
        ("pick", "playback", "yes", "colorist"),
        ("help", "playback", "retake", "colorist"),
        ("forget", "q_tan", "cancel", "colorist"),
        ("find", "q_jewellery", "restart", "colorist"),
        # help and forget mid-study leave it for their own nodes
        ("profile", "q_jewellery", "help", "help"),
        ("find", "playback", "forget", "forget"),
        # no label mid-study: routed as the router read, as if no study
        ("find", "playback", None, "coming_soon"),
        ("profile", "q_jewellery", None, "stylist"),
        ("colour_study", "q_tan", None, "colorist"),
        # awaiting a selfie, only cancel and restart go to the study
        ("find", "awaiting_selfie", "cancel", "colorist"),
        ("help", "awaiting_selfie", "restart", "colorist"),
        ("find", "awaiting_selfie", "help", "coming_soon"),
        ("find", "awaiting_selfie", "forget", "coming_soon"),
        ("help", "awaiting_selfie", None, "help"),
    ],
)
def test_choose_route_reads_the_study_label(kind, step, choice, route):
    intent = Intent(kind=kind)
    assert choose_route(intent, step, False, study_choice=choice) == route


def test_choose_route_keeps_image_and_currency_rules_before_the_study_label():
    intent = Intent(kind="find")
    assert choose_route(intent, "q_tan", True, study_choice="tans") == "coming_soon"
    assert choose_route(intent, "q_tan", False, True, study_choice="tans") == "stylist"


@pytest.mark.parametrize(
    ("kind", "step", "has_image", "route"),
    [
        ("help", None, False, "stylist"),
        ("find", None, False, "stylist"),
        ("profile", "q_tan", False, "stylist"),
        # an image is still a selfie or an outfit photo
        ("help", "awaiting_selfie", True, "colorist"),
        ("help", None, True, "coming_soon"),
    ],
)
def test_a_currency_answer_goes_to_the_stylist(kind, step, has_image, route):
    assert (
        choose_route(Intent(kind=kind), step, has_image, currency_answer=True) == route
    )


# --- every route through the graph -------------------------------------------------


def test_help_lists_what_works_today():
    rig = Rig([Intent(kind="help")])

    result = rig.turn("what can you do?")

    assert result.text == HELP_BEFORE_SEARCH
    for words in ("size", "budget", "exact", "colour", "forget me"):
        assert words in HELP_BEFORE_SEARCH.lower()
    assert result.parts == ()


def test_router_sees_the_study_step_the_image_and_the_last_reply():
    rig = Rig([Intent(kind="help")])
    rig.turn("hi")
    rig.put_study("q_tan")

    rig.turn("hello again")

    first, second = rig.router.calls
    assert first[1].study_step is None
    assert first[1].last_reply is None
    assert first[1].has_image is False
    assert second[0] == "hello again"
    assert second[1].study_step == "q_tan"
    assert second[1].last_reply == HELP_BEFORE_SEARCH


def test_mixed_profile_message_saves_the_facts_and_says_the_summary():
    rig = Rig([Intent(kind="profile", facts=MIXED_FACTS)])

    result = rig.turn(MIXED)

    profile = rig.profile()
    assert profile.size_for("top").value == "M"
    assert profile.budget.max_price == Decimal(80)
    assert profile.summary() in result.text
    assert _parts(result, "data-profile") == [
        {"type": "data-profile", "data": {"summary": profile.summary()}}
    ]


UNDER_80 = StatedFacts(budget=StatedBudget(kind="max_price", max_price=Decimal(80)))


def test_a_budget_without_currency_is_asked_about_then_saved():
    rig = Rig(
        [Intent(kind="profile", facts=UNDER_80), Intent(kind="help")],
        classifier=ScriptedClassifier(confirms=[True]),
    )

    asked = rig.turn("keep it under 80")

    assert asked.text.endswith(ASK_CURRENCY)
    assert asked.parts == ()
    assert rig.profile().budget is None
    assert rig.profile().pending_budget is not None
    assert rig.classifier.calls == []

    saved = rig.turn("cad")

    assert rig.classifier.calls == [("confirm", ASK_CURRENCY, "cad", CURRENCY_ANSWER)]

    assert rig.profile().budget.currency == "CAD"
    assert rig.profile().pending_budget is None
    assert "under 80 CAD" in saved.text
    assert _parts(saved, "data-profile") == [
        {"type": "data-profile", "data": {"summary": "under 80 CAD"}}
    ]
    assert len(rig.agent.calls) == 1


def test_a_bare_dollar_sign_is_asked_again():
    rig = Rig(
        [Intent(kind="profile", facts=UNDER_80), Intent(kind="help")],
        classifier=ScriptedClassifier(confirms=[True]),
    )
    rig.turn("keep it under 80")

    again = rig.turn("$")

    assert again.text.endswith(ASK_CURRENCY)
    assert again.text != HELP_BEFORE_SEARCH
    assert rig.profile().budget is None


def test_without_a_pending_budget_a_currency_word_routes_as_read():
    rig = Rig([Intent(kind="help")], classifier=ScriptedClassifier(confirms=[True]))

    assert rig.turn("cad").text == HELP_BEFORE_SEARCH
    assert rig.classifier.calls == []


@pytest.mark.parametrize(
    "classifier",
    [
        ScriptedClassifier(confirms=[False]),
        ScriptedClassifier(confirms=[None]),
        ScriptedClassifier(error=ClassifierFailed("down")),
    ],
    ids=["no", "unsure", "down"],
)
def test_a_reply_not_confirmed_as_the_currency_routes_as_read(classifier):
    rig = Rig(
        [Intent(kind="profile", facts=UNDER_80), Intent(kind="help")],
        classifier=classifier,
    )
    rig.turn("keep it under 80")

    reply = rig.turn("cad")

    assert reply.text == HELP_BEFORE_SEARCH
    assert rig.profile().pending_budget is not None


def test_an_unexpected_failure_in_one_call_surfaces_as_itself():
    rig = Rig(
        [Intent(kind="profile", facts=UNDER_80), Intent(kind="help")],
        classifier=ScriptedClassifier(error=RuntimeError("boom")),
    )
    rig.turn("keep it under 80")

    with pytest.raises(RuntimeError, match="boom"):
        rig.turn("cad")


def test_profile_message_that_changes_nothing_sends_no_profile_part():
    rig = Rig([Intent(kind="profile")])

    result = rig.turn("what do you know about me?")

    assert "I don't have any of your details yet." in result.text
    assert result.parts == ()


def test_mixed_find_message_is_coming_soon_with_an_offer_and_saves_nothing():
    rig = Rig([Intent(kind="find", facts=MIXED_FACTS)])

    result = rig.turn(MIXED)

    assert result.text == f"{SEARCH_SOON} {offer_line(MIXED_FACTS)}"
    assert rig.profile() == Profile()
    assert rig.profiles.saves == []
    assert rig.agent.calls == []
    assert result.parts == ()


@pytest.mark.parametrize("kind", ["find", "pick", "revise", "correction"])
def test_shopping_intents_are_coming_soon(kind):
    rig = Rig([Intent(kind=kind)])

    assert rig.turn("show me jackets").text == SEARCH_SOON


def test_colour_study_starts_the_study():
    rig = Rig([Intent(kind="colour_study")])

    result = rig.turn("what are my colours?")

    assert result.text == ASK_SELFIE
    assert rig.study().step == "awaiting_selfie"
    assert _parts(result, "data-study") == [
        {"type": "data-study", "data": {"step": "awaiting_selfie"}}
    ]


def test_image_while_awaiting_a_selfie_is_the_selfie():
    rig = Rig([Intent(kind="find")])
    rig.put_study("awaiting_selfie")

    result = rig.turn("", selfie=SELFIE)

    assert ASK_JEWELLERY in result.text
    assert rig.study().step == "q_jewellery"
    assert rig.inbox.takes == [(SELFIE, OWNER)]
    assert rig.inbox.deleted == [SELFIE]
    assert rig.router.calls[0][1].has_image is True
    assert _parts(result, "data-study") == [
        {"type": "data-study", "data": {"step": "q_jewellery"}}
    ]


@pytest.mark.parametrize("step", [None, "q_jewellery", "playback"])
def test_image_with_no_study_awaiting_a_selfie_is_an_outfit_photo(step):
    rig = Rig([Intent(kind="colour_study")])
    if step is not None:
        rig.put_study(step)
    before = rig.study()

    result = rig.turn("", selfie=SELFIE)

    assert result.text == OUTFIT_PHOTO_SOON
    # deleted at once, never read
    assert rig.inbox.discards == [(SELFIE, OWNER)]
    assert rig.inbox.deleted == [SELFIE]
    assert rig.inbox.takes == []
    assert rig.analyser.calls == []
    assert rig.study() == before


def test_with_the_agent_the_router_is_never_called():
    shopper = StubShopper(lambda text: ShopperReply(text=f"agent heard: {text}"))
    rig = Rig(router_error=ChatFailed("would fail if called"), shopper=shopper)

    result = rig.turn("a blue polo")

    assert result.text == "agent heard: a blue polo"
    assert rig.router.calls == []


def test_the_study_part_travels_with_an_agent_reply():
    class Study:
        step = "awaiting_selfie"
        season = None
        palette = ()
        text = "Send a selfie."

    rig = Rig(shopper=StubShopper(ShopperReply(text="Let's start.", study=Study())))

    result = rig.turn("colour study please")

    assert [p["data"]["step"] for p in result.parts if p["type"] == "data-study"] == [
        "awaiting_selfie"
    ]


def test_an_image_the_router_could_not_read_is_deleted_unread():
    rig = Rig(router_error=ChatFailed("timeout"))

    result = rig.turn("", selfie=SELFIE)

    assert result.text == NOT_UNDERSTOOD
    assert rig.inbox.discards == [(SELFIE, OWNER)]
    assert rig.inbox.takes == []
    assert rig.analyser.calls == []


def test_a_study_answer_goes_to_the_study_whatever_the_router_read():
    rig = Rig([Intent(kind="profile")], classifier=ScriptedClassifier(["gold"]))
    rig.put_study("q_jewellery")

    result = rig.turn("gold, definitely")

    assert result.text == ASK_TAN
    assert rig.study().step == "q_tan"
    assert rig.agent.calls == []
    assert rig.classifier.calls[-1][:3] == ("choose", ASK_JEWELLERY, "gold, definitely")
    assert rig.router.calls[-1][0] == "gold, definitely"


@pytest.mark.parametrize(
    ("choice", "reply"), [("help", HELP_BEFORE_SEARCH), ("forget", CONFIRM_FORGET)]
)
def test_help_and_forget_mid_study_leave_the_study_as_it_was(choice, reply):
    rig = Rig([Intent(kind="profile")], classifier=ScriptedClassifier([choice]))
    rig.put_study("q_tan")
    before = rig.study()

    result = rig.turn("hm, what is this?")

    assert result.text == reply
    assert rig.study() == before


def test_no_study_label_mid_study_routes_as_the_router_read():
    rig = Rig([Intent(kind="find")], classifier=ScriptedClassifier([None]))
    rig.put_study("playback")
    before = rig.study()

    result = rig.turn("show me some jackets")

    assert result.text == SEARCH_SOON
    assert rig.study() == before


def test_a_classifier_failure_mid_study_is_not_caught_by_the_study():
    rig = Rig(
        [Intent(kind="colour_study")],
        classifier=ScriptedClassifier(error=ClassifierFailed("down")),
    )
    rig.put_study("q_jewellery")

    result = rig.turn("gold")

    assert result.text == f"{NOT_CAUGHT} {ASK_JEWELLERY}"
    assert rig.study().step == "q_jewellery"


def test_text_while_awaiting_a_selfie_is_classified_for_cancel_and_restart():
    rig = Rig([Intent(kind="find")], classifier=ScriptedClassifier(["restart"]))
    rig.put_study("awaiting_selfie")

    result = rig.turn("start over")

    assert result.text == ASK_SELFIE
    assert rig.classifier.calls[-1][:3] == ("choose", ASK_SELFIE, "start over")


def test_no_study_and_an_image_ask_the_classifier_nothing():
    rig = Rig([Intent(kind="colour_study")], classifier=ScriptedClassifier(["yes"]))
    rig.turn("find my colours")
    rig.turn("", selfie=SELFIE)
    assert rig.classifier.calls == []


def test_cancel_during_the_study_drops_it():
    rig = Rig([Intent(kind="colour_study")], classifier=ScriptedClassifier(["cancel"]))
    rig.put_study("q_tan")

    result = rig.turn("cancel")

    assert rig.study() is None
    assert _parts(result, "data-study") == [
        {"type": "data-study", "data": {"step": None}}
    ]


def test_full_colour_study_across_turns_saves_the_season():
    rig = Rig(
        [Intent(kind="colour_study")],
        classifier=ScriptedClassifier(["gold", "tans", "yes"]),
    )

    rig.turn("find my colours")
    rig.turn("", selfie=SELFIE)
    rig.turn("gold")
    playback = rig.turn("I tan")
    confirmed = rig.turn("yes")

    season = _parts(playback, "data-palette")[0]["data"]["season"]
    assert _parts(playback, "data-palette") == [
        {
            "type": "data-palette",
            "data": {
                "season": season,
                "colours": list(PALETTES[season]),
                "confirmed": False,
            },
        }
    ]
    assert _parts(confirmed, "data-palette") == [
        {
            "type": "data-palette",
            "data": {
                "season": season,
                "colours": list(PALETTES[season]),
                "confirmed": True,
            },
        }
    ]
    assert _parts(confirmed, "data-study") == [
        {"type": "data-study", "data": {"step": "confirmed"}}
    ]
    profile = rig.profile()
    assert profile.colour == ColourFact(season=season, confirmed_at=NOW)
    assert _parts(confirmed, "data-profile") == [
        {"type": "data-profile", "data": {"summary": profile.summary()}}
    ]
    assert rig.study() is None
    # the stored assistant message keeps its parts, for history
    assert rig.messages()[-1].parts == confirmed.parts


def _nothing_deleted(rig):
    assert rig.blobs.deleted_users == []
    assert rig.inbox.deleted_owners == []
    assert len(asyncio.run(rig.conversations.list_conversations(USER))) == 1


@pytest.mark.parametrize(
    "named",
    [
        # how the Router reads "forget me" and "delete my data": every kind named
        StatedFacts(forget=FACT_KINDS),
        StatedFacts(forget=FACT_KINDS, forget_sizes=("top",)),
        # every kind but the optional ones added later
        StatedFacts(
            forget=tuple(
                k
                for k in FACT_KINDS
                if k
                not in ("country", "gender", "currency", "personal_style", "fragrance")
            )
        ),
        # the five kinds the Router read before country existed
        StatedFacts(
            forget=("sizes", "measurements", "budget", "match", "colour"),
        ),
    ],
)
def test_forget_naming_every_kind_asks_to_confirm_and_deletes_nothing(named):
    rig = Rig(
        [Intent(kind="profile", facts=MIXED_FACTS), Intent(kind="forget", facts=named)]
    )
    rig.turn(MIXED)
    stylist_calls = len(rig.agent.calls)

    result = rig.turn("forget me")

    assert result.text == CONFIRM_FORGET
    assert rig.profile().forget_asked_at == NOW
    assert rig.profile().budget is not None
    assert len(rig.profile().sizes) == 1
    assert len(rig.agent.calls) == stylist_calls
    _nothing_deleted(rig)


def test_forget_naming_some_kinds_still_forgets_just_those():
    rig = Rig(
        [
            Intent(kind="profile", facts=MIXED_FACTS),
            Intent(kind="forget", facts=StatedFacts(forget=("budget",))),
        ]
    )
    rig.turn(MIXED)

    rig.turn("forget my budget")

    assert rig.profile().forget_asked_at is None
    assert rig.profile().budget is None
    assert len(rig.profile().sizes) == 1


def test_forgetting_the_last_fact_empties_the_profile_without_the_forgotten_flag():
    rig = Rig(
        [
            Intent(kind="profile", facts=MIXED_FACTS),
            Intent(kind="forget", facts=StatedFacts(forget=("sizes", "budget"))),
        ]
    )
    rig.turn(MIXED)

    result = rig.turn("forget my size and budget")

    assert rig.profile() == Profile()
    parts = _parts(result, "data-profile")
    assert parts == [{"type": "data-profile", "data": {"summary": ""}}]


def test_forget_with_nothing_named_asks_to_confirm_and_deletes_nothing():
    rig = Rig([Intent(kind="profile", facts=MIXED_FACTS), Intent(kind="forget")])
    rig.turn(MIXED)
    rig.blobs.put(USER, rig.conversation_id, "boxed.png")
    stylist_calls = len(rig.agent.calls)

    result = rig.turn("forget me")

    assert result.text == CONFIRM_FORGET
    assert rig.profile().forget_asked_at == NOW
    assert rig.profile().forget_asked_in == rig.conversation_id
    assert rig.profile().budget is not None
    assert len(rig.agent.calls) == stylist_calls
    assert rig.classifier.calls == []
    _nothing_deleted(rig)
    assert rig.messages()[-1].text == CONFIRM_FORGET


def test_yes_to_the_confirmation_deletes_everything():
    rig = Rig(
        [Intent(kind="profile", facts=MIXED_FACTS), Intent(kind="forget")],
        classifier=ScriptedClassifier(confirms=[True]),
    )
    rig.turn(MIXED)
    asyncio.run(
        rig.studies.save(USER, ColourStudy(step="awaiting_selfie", updated_at=NOW))
    )
    rig.blobs.put(USER, rig.conversation_id, "boxed.png")
    rig.turn("forget me")

    result = rig.turn("yes", now=NOW + timedelta(minutes=9))

    assert result.text == FORGOTTEN
    assert ("confirm", CONFIRM_FORGET, "yes", None) in rig.classifier.calls
    assert rig.profile() == Profile()
    assert rig.study() is None
    assert asyncio.run(rig.conversations.list_conversations(USER)) == ()
    assert rig.blobs.names(USER) == ()
    assert rig.blobs.deleted_users == [USER]
    assert rig.inbox.deleted_owners == [OWNER]
    assert _parts(result, "data-profile") == [
        {"type": "data-profile", "data": {"summary": "", "forgotten": True}}
    ]


def test_with_the_agent_a_yes_to_its_forget_question_still_deletes_everything():
    rig = Rig(classifier=ScriptedClassifier(confirms=[True]), shopper=StubShopper())
    # what the agent's request_forget tool does
    asyncio.run(
        rig.profiles.save(USER, Profile().ask_to_forget(NOW, rig.conversation_id))
    )

    result = rig.turn("yes", now=NOW + timedelta(minutes=2))

    assert result.text == FORGOTTEN
    assert rig.profile() == Profile()
    assert rig.router.calls == []
    assert _parts(result, "data-profile") == [
        {"type": "data-profile", "data": {"summary": "", "forgotten": True}}
    ]


def test_no_to_the_confirmation_keeps_everything():
    rig = Rig(
        [Intent(kind="profile", facts=MIXED_FACTS), Intent(kind="forget")],
        classifier=ScriptedClassifier(confirms=[False]),
    )
    rig.turn(MIXED)
    rig.blobs.put(USER, rig.conversation_id, "boxed.png")
    rig.turn("forget me")
    before = rig.profile().drop_forget_request()

    result = rig.turn("no")

    assert result.text == NOTHING_DELETED
    assert rig.profile() == before
    _nothing_deleted(rig)


@pytest.mark.parametrize(
    "classifier",
    [
        ScriptedClassifier(confirms=[None]),
        ScriptedClassifier(error=ClassifierFailed("down")),
    ],
    ids=["unclear", "down"],
)
def test_an_unclear_answer_deletes_nothing_and_routes_as_read(classifier):
    rig = Rig([Intent(kind="forget"), Intent(kind="help")], classifier=classifier)
    rig.blobs.put(USER, rig.conversation_id, "boxed.png")
    rig.turn("forget me")

    result = rig.turn("what can you do?")

    assert result.text == HELP_BEFORE_SEARCH
    assert rig.profile().forget_asked_at is None
    _nothing_deleted(rig)


def test_an_expired_forget_request_is_cleared_and_ignored():
    rig = Rig(
        [Intent(kind="forget"), Intent(kind="help")],
        classifier=ScriptedClassifier(confirms=[True]),
    )
    rig.blobs.put(USER, rig.conversation_id, "boxed.png")
    rig.turn("forget me")

    result = rig.turn("yes", now=NOW + timedelta(minutes=10))

    assert result.text == HELP_BEFORE_SEARCH
    assert rig.classifier.calls == []
    assert rig.profile().forget_asked_at is None
    _nothing_deleted(rig)


def test_a_yes_in_another_conversation_drops_the_request_and_deletes_nothing():
    rig = Rig(
        [Intent(kind="forget"), Intent(kind="help")],
        classifier=ScriptedClassifier(confirms=[True]),
    )
    rig.blobs.put(USER, rig.conversation_id, "boxed.png")
    rig.turn("forget me")
    other = asyncio.run(rig.conversations.create_conversation(USER, NOW)).id

    result = rig.turn("yes", conversation_id=other)

    assert result.text == HELP_BEFORE_SEARCH
    assert rig.classifier.calls == []
    assert rig.profile().forget_asked_at is None
    assert rig.profile().forget_asked_in is None
    assert rig.blobs.deleted_users == []
    assert rig.inbox.deleted_owners == []
    assert len(asyncio.run(rig.conversations.list_conversations(USER))) == 2


def test_a_yes_with_no_forget_request_deletes_nothing():
    rig = Rig([Intent(kind="help")], classifier=ScriptedClassifier(confirms=[True]))
    rig.blobs.put(USER, rig.conversation_id, "boxed.png")

    result = rig.turn("yes")

    assert result.text == HELP_BEFORE_SEARCH
    assert rig.classifier.calls == []
    _nothing_deleted(rig)


def test_an_image_while_a_forget_is_pending_clears_it_and_deletes_nothing():
    rig = Rig(
        [Intent(kind="forget"), Intent(kind="help")],
        classifier=ScriptedClassifier(confirms=[True]),
    )
    rig.blobs.put(USER, rig.conversation_id, "boxed.png")
    rig.turn("forget me")

    result = rig.turn("yes", selfie=SELFIE)

    assert result.text == OUTFIT_PHOTO_SOON
    assert rig.classifier.calls == []
    assert rig.profile().forget_asked_at is None
    _nothing_deleted(rig)


def test_the_forget_answer_decides_before_a_pending_currency():
    rig = Rig(
        [
            Intent(kind="profile", facts=UNDER_80),
            Intent(kind="forget"),
            Intent(kind="profile"),
        ],
        # "forget me" is not the currency; then "yes" confirms both questions
        classifier=ScriptedClassifier(confirms=[False, True]),
    )
    rig.turn("keep it under 80")
    assert rig.turn("forget me").text == CONFIRM_FORGET

    result = rig.turn("yes")

    assert result.text == FORGOTTEN
    assert rig.profile() == Profile()


def test_a_yes_deletes_even_when_the_router_fails():
    rig = Rig(
        router_error=ChatFailed("timeout"),
        classifier=ScriptedClassifier(confirms=[True]),
    )
    asyncio.run(
        rig.profiles.save(USER, Profile().ask_to_forget(NOW, rig.conversation_id))
    )

    result = rig.turn("yes")

    assert result.text == FORGOTTEN
    assert rig.inbox.deleted_owners == [OWNER]


@pytest.mark.parametrize(
    "text", ["forget everything about my budget", "forget me... well, my budget"]
)
def test_named_facts_are_forgotten_and_nothing_else(text):
    rig = Rig(
        [
            Intent(kind="profile", facts=MIXED_FACTS),
            Intent(kind="forget", facts=StatedFacts(forget=("budget",))),
        ]
    )
    rig.turn(MIXED)
    rig.blobs.put(USER, rig.conversation_id, "boxed.png")
    assert rig.profile().budget is not None

    result = rig.turn(text)

    assert result.text.startswith("Got it.")
    assert rig.profile().budget is None
    assert rig.profile().sizes
    assert rig.blobs.deleted_users == []
    assert rig.inbox.deleted_owners == []
    assert len(asyncio.run(rig.conversations.list_conversations(USER))) == 1


def test_forget_one_fact_goes_through_the_facts_turn():
    rig = Rig([Intent(kind="forget", facts=StatedFacts(forget=("match",)))])
    asyncio.run(
        rig.profiles.save(
            USER, Profile().set(MatchPreference(value="style", confirmed_at=NOW), NOW)
        )
    )

    result = rig.turn("forget whether I like exact or style")

    assert rig.profile().match is None
    assert result.text.startswith("Got it.")
    assert len(asyncio.run(rig.conversations.list_conversations(USER))) == 1
    assert _parts(result, "data-profile") == [
        {"type": "data-profile", "data": {"summary": ""}}
    ]


def test_router_failure_is_a_friendly_reply():
    rig = Rig(router_error=ChatFailed("timeout"))

    result = rig.turn("hello")

    assert result == TurnResult(text=NOT_UNDERSTOOD, parts=())
    assert [m.text for m in rig.messages()] == ["hello", NOT_UNDERSTOOD]


def test_store_errors_propagate():
    class BrokenStudies(InMemoryColourStudyStore):
        async def load(self, user_key):
            raise UpstreamError("db down")

    rig = Rig([Intent(kind="help")], studies=BrokenStudies())

    with pytest.raises(UpstreamError):
        rig.turn("hi")


def test_unknown_conversation_raises_and_calls_nothing():
    rig = Rig([Intent(kind="help")])

    with pytest.raises(ConversationNotFound):
        rig.turn("hi", conversation_id="conversation-404")
    assert rig.router.calls == []


def test_messages_are_appended_to_the_conversation_in_order():
    rig = Rig([Intent(kind="help"), Intent(kind="find")])

    rig.turn("hi")
    rig.turn("find me a coat")

    messages = rig.messages()
    assert [(m.role, m.text) for m in messages] == [
        ("user", "hi"),
        ("assistant", HELP_BEFORE_SEARCH),
        ("user", "find me a coat"),
        ("assistant", SEARCH_SOON),
    ]
    assert all(isinstance(m, ConversationMessage) for m in messages)
    assert len({m.id for m in messages}) == 4
    assert all(m.created_at == NOW for m in messages)


def test_a_turn_stores_both_messages_under_the_ids_the_caller_gave():
    rig = Rig([Intent(kind="help")])

    asyncio.run(
        run_turn(
            rig.graph,
            rig.deps,
            user_key=USER,
            owner=OWNER,
            conversation_id=rig.conversation_id,
            text="what can you do?",
            now=NOW,
            user_message_id="user-msg-1",
            reply_message_id="reply-msg-1",
        )
    )

    assert [(m.id, m.role) for m in rig.messages()] == [
        ("user-msg-1", "user"),
        ("reply-msg-1", "assistant"),
    ]


# --- telemetry


def _recording_tracer():
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return provider.get_tracer("test"), exporter


def test_the_turn_span_names_the_prompt_version_of_the_agent(monkeypatch):
    from coolhunter_api.entrypoints import shopper_graph

    tracer, exporter = _recording_tracer()
    monkeypatch.setattr(shopper_graph, "_tracer", tracer)
    rig = Rig(
        shopper=StubShopper(ShopperReply(text="Hello."), prompt_version="abc123def456")
    )

    rig.turn("hi")

    (span,) = exporter.get_finished_spans()
    assert span.attributes["coolhunter.prompt.name"] == "shopper-agent"
    assert span.attributes["coolhunter.prompt.version"] == "abc123def456"


def test_each_turn_is_one_invoke_agent_span_for_the_agents_page(monkeypatch):
    from coolhunter_api.entrypoints import shopper_graph

    tracer, exporter = _recording_tracer()
    monkeypatch.setattr(shopper_graph, "_tracer", tracer)
    rig = Rig([Intent(kind="help")])

    rig.turn("what can you do? my email is a@b.c")

    (span,) = exporter.get_finished_spans()
    assert span.name == "invoke_agent coolhunter-shopper"
    assert span.attributes["gen_ai.operation.name"] == "invoke_agent"
    assert span.attributes["gen_ai.agent.name"] == "coolhunter-shopper"
    # the message itself is never an attribute
    assert not any("a@b.c" in str(v) for v in span.attributes.values())


def test_the_turn_span_carries_what_the_turn_cost(monkeypatch):
    from coolhunter_api.entrypoints import shopper_graph
    from coolhunter_api.infrastructure import turn_cost

    tracer, exporter = _recording_tracer()
    monkeypatch.setattr(shopper_graph, "_tracer", tracer)
    rig = Rig([Intent(kind="help")])
    read = rig.router.read

    async def paid_read(text, context):
        turn_cost.add(0.003)  # what a Router call through the Gateway reports
        turn_cost.note_model("openai/gpt-6-luna")  # the fallback answered it
        return await read(text, context)

    monkeypatch.setattr(rig.router, "read", paid_read)

    rig.turn("what can you do?")

    (span,) = exporter.get_finished_spans()
    assert span.attributes["operation.cost"] == 0.003
    assert span.attributes["coolhunter.chat_models"] == ("openai/gpt-6-luna",)


# --- the finder: catalog search for find and revise --------------------------------

LINEN = Intent(kind="find", query="white linen shirt", search=SearchAsk())
SHIRT_TOP = Intent(
    kind="find", query="linen shirt", search=SearchAsk(garment_class="top")
)
MORE = Intent(kind="revise", search=SearchAsk(more=True))


def _variant(pid, size="M", price=Decimal("123.45"), seller="Shop X"):
    return CatalogVariant(
        id=f"{pid}/v1",
        title=f"{size} / White",
        price=price,
        currency="USD",
        available=True,
        seller=seller,
        url="https://example.test/p",
        options={"Size": size, "Color": "White"},
    )


def _product(n, size="M", **variant):
    pid = f"gid://shopify/p/test-{n}"
    return CatalogProduct(
        id=pid,
        title=f"Test shirt {n}",
        image_url=None,
        variants=(_variant(pid, size, **variant),),
    )


def _page(*ns, cursor="c2"):
    return CatalogPage(products=tuple(_product(n) for n in ns), cursor=cursor)


def _with_country(rig, code="US", **update):
    profile = Profile(country=CountryFact(code=code, confirmed_at=NOW))
    asyncio.run(rig.profiles.save(USER, profile.model_copy(update=update)))


def _products(result):
    return _parts(result, "data-products")


@pytest.mark.parametrize("kind", ["find", "revise"])
def test_find_routes_to_finder_only_when_enabled(kind):
    intent = Intent(kind=kind)
    assert choose_route(intent, None, False, catalog=True) == "finder"
    assert choose_route(intent, None, False, catalog=False) == "coming_soon"
    assert choose_route(intent, None, False) == "coming_soon"

    # wired but switched off: today's reply, and the catalog is never called
    catalog = FakeCatalog([_page(1)])
    rig = Rig(
        [Intent(kind=kind, query="linen shirt")], catalog=catalog, catalog_enabled=False
    )
    _with_country(rig)

    result = rig.turn("find me a linen shirt")

    assert result.text == SEARCH_SOON
    assert _products(result) == []
    assert catalog.searches == []


@pytest.mark.parametrize("kind", ["pick", "correction"])
def test_pick_and_photo_stay_coming_soon(kind):
    assert choose_route(Intent(kind=kind), None, False, catalog=True) == "coming_soon"
    # an image is an outfit photo, unless it is the selfie the study awaits
    find = Intent(kind="find")
    assert choose_route(find, None, True, catalog=True) == "coming_soon"
    assert choose_route(find, "awaiting_selfie", True, catalog=True) == "colorist"

    catalog = FakeCatalog([_page(1)])
    rig = Rig([Intent(kind=kind)], catalog=catalog)
    _with_country(rig)
    assert rig.turn("the second one").text == COMING_SOON

    photo = Rig([LINEN], catalog=catalog)
    assert photo.turn("", selfie=SELFIE).text == OUTFIT_PHOTO_SOON
    assert catalog.searches == []


def test_finder_reply_has_no_price_or_shop():
    catalog = FakeCatalog([_page(1, 2, 3)])
    rig = Rig([SHIRT_TOP], catalog=catalog)
    _with_country(
        rig, sizes=(SizeFact(garment_class="top", value="M", confirmed_at=NOW),)
    )

    result = rig.turn("find me a linen shirt")

    assert "Shop X" not in result.text
    assert "123" not in result.text
    assert "Test shirt" not in result.text
    # it names the count, the garment words, the size and the country
    for words in ("3", "linen shirt", "M", "US"):
        assert words in result.text
    stored = rig.messages()[-1]
    assert stored.text == result.text
    assert "Shop X" not in str(stored.parts) and "123" not in str(stored.parts)


def test_finder_reply_names_the_max_price_and_currency():
    catalog = FakeCatalog([_page(1)])
    budget = StatedBudget(kind="max_price", max_price=Decimal(50), currency="USD")
    rig = Rig(
        [LINEN.model_copy(update={"facts": StatedFacts(budget=budget)})],
        catalog=catalog,
    )
    _with_country(rig)

    result = rig.turn("a white linen shirt under 50 dollars")

    assert "50 USD" in result.text
    assert "1 " in result.text


PART_KEYS = {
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


def test_products_part_holds_only_refs_reasons_and_the_recorded_search():
    catalog = FakeCatalog([_page(1, 2)])
    rig = Rig([LINEN], catalog=catalog)
    _with_country(rig)

    result = rig.turn("find me a white linen shirt")

    [part] = _products(result)
    data = part["data"]
    assert set(data) == PART_KEYS
    assert re.fullmatch(r"[0-9a-f]{32}", data["search_id"])
    assert data["search_title"] == "white linen shirt"
    assert data["query"] == "white linen shirt"
    # one match per item, reason labels and unknowns only
    assert len(data["matches"]) == len(data["items"])
    assert all(set(m) == {"reasons"} for m in data["matches"])
    assert GarmentRequest.model_validate(data["request"]).description == (
        "white linen shirt"
    )
    assert GarmentRankContext.model_validate(data["rank_context"]).mode == "style"
    assert last_search(rig.messages()) == LastSearch.model_validate(
        {k: data[k] for k in ("query", "filters", "cursor", "request", "rank_context")}
    )
    for word in ("Test shirt", "Shop X", "123", "example.test"):
        assert word not in str(data)
    assert data["cursor"] == "c2"
    assert CatalogFilters.model_validate(data["filters"]).country == "US"
    assert data["items"] == [
        {
            "product_id": "gid://shopify/p/test-1",
            "variant_id": "gid://shopify/p/test-1/v1",
        },
        {
            "product_id": "gid://shopify/p/test-2",
            "variant_id": "gid://shopify/p/test-2/v1",
        },
    ]
    assert set(data["filters"]) <= set(CatalogFilters.model_fields)
    # stored with the reply, as streamed
    assert rig.messages()[-1].parts == (part,)


def test_show_more_reads_last_products_part():
    catalog = FakeCatalog([_page(1, cursor="c2"), _page(2, cursor="c3")])
    rig = Rig([LINEN, MORE], catalog=catalog)
    _with_country(rig)

    first = rig.turn("find me a white linen shirt")
    second = rig.turn("show me more")

    assert [s[2] for s in catalog.searches] == [None, "c2"]
    assert catalog.searches[1][0] == "white linen shirt"
    assert catalog.searches[1][1] == catalog.searches[0][1]
    assert _products(second)[0]["data"]["cursor"] == "c3"
    assert _products(first)[0]["data"]["cursor"] == "c2"
    # each search is its own reference
    assert (
        _products(first)[0]["data"]["search_id"]
        != _products(second)[0]["data"]["search_id"]
    )


def test_a_title_that_matches_a_typed_message_is_not_echoed():
    catalog = FakeCatalog([_page(1)])
    rig = Rig([Intent(kind="find", search=SearchAsk(colour="red"))], catalog=catalog)
    _with_country(rig)

    result = rig.turn("red")

    assert _products(result)[0]["data"]["search_title"] == SEARCH_WORDS


def test_a_part_with_24_candidates_keeps_every_ref_and_reason():
    catalog = FakeCatalog([_page(*range(1, 25))])
    rig = Rig([LINEN], catalog=catalog)
    _with_country(rig)

    data = _products(rig.turn("find me a white linen shirt"))[0]["data"]

    assert len(data["items"]) == len(data["matches"]) == 24
    assert len(json.dumps(data)) < 16 * 1024


def test_last_search_reads_the_newest_products_part():
    filters = CatalogFilters(country="GB", max_price=Decimal(90), currency="GBP")

    def message(n, parts):
        return ConversationMessage(
            id=f"m{n}", role="assistant", text="", parts=parts, created_at=NOW
        )

    def part(query, cursor):
        return {
            "type": "data-products",
            "data": {
                "query": query,
                "filters": filters.model_dump(mode="json"),
                "cursor": cursor,
                "items": [],
            },
        }

    messages = [
        message(1, (part("old coat", "a"),)),
        message(2, ({"type": "data-profile", "data": {"summary": ""}},)),
        message(3, (part("wool coat", "b"),)),
        message(4, ()),
    ]
    assert last_search(messages) == LastSearch(
        query="wool coat", filters=filters, cursor="b"
    )
    assert last_search(messages[1:2]) is None
    assert last_search([]) is None
    broken = message(5, ({"type": "data-products", "data": {"query": 1}},))
    assert last_search([*messages, broken]) == last_search(messages)

    # a part that also records its request and rank context reads them back
    request = GarmentRequest(description="wool coat", scope="other")
    context = GarmentRankContext(
        preferences=(
            RankPreference(
                category="material", value="wool", polarity="like", source="quiz"
            ),
        ),
        mode="style",
    )
    full = part("wool coat", "c")
    full["data"]["request"] = request.model_dump(mode="json")
    full["data"]["rank_context"] = context.model_dump(mode="json")
    assert last_search([message(6, (full,))]) == LastSearch(
        query="wool coat",
        filters=filters,
        cursor="c",
        request=request,
        rank_context=context,
    )
    # an unreadable optional field drops; the search itself still loads
    odd = part("wool coat", "d")
    odd["data"]["rank_context"] = {"mode": "nonsense"}
    assert last_search([message(7, (odd,))]) == LastSearch(
        query="wool coat", filters=filters, cursor="d"
    )
    # each optional field is read on its own: a bad rank context keeps the request
    odd["data"]["request"] = request.model_dump(mode="json")
    assert last_search([message(8, (odd,))]) == LastSearch(
        query="wool coat", filters=filters, cursor="d", request=request
    )


def test_ask_country_sets_asked_at():
    catalog = FakeCatalog([_page(1)])
    rig = Rig([LINEN], catalog=catalog)

    result = rig.turn("find me a white linen shirt")

    assert ASK_COUNTRY.startswith("Which country should I search shops that ship to?")
    assert result.text == ASK_COUNTRY
    assert rig.profile().country_asked_at == NOW
    assert catalog.searches == []
    assert _products(result) == []


class _FailingCatalog(FakeCatalog):
    def __init__(self, error):
        super().__init__()
        self._error = error

    async def search(self, query, filters, cursor=None):
        self.searches.append((query, filters, cursor))
        raise self._error


@pytest.mark.parametrize(
    "error", [CatalogBusy("rate limited"), UpstreamError("catalog: HTTP 500")]
)
def test_busy_reply(error):
    catalog = _FailingCatalog(error)
    rig = Rig([LINEN], catalog=catalog)
    _with_country(rig)

    result = rig.turn("find me a white linen shirt")

    assert result.text == CATALOG_BUSY
    assert "try again shortly" in CATALOG_BUSY
    assert len(catalog.searches) == 1
    assert _products(result) == []


def test_no_results_names_the_filters_and_keeps_the_search():
    catalog = FakeCatalog([CatalogPage(products=(), cursor=None)])
    rig = Rig([SHIRT_TOP], catalog=catalog)
    _with_country(
        rig, sizes=(SizeFact(garment_class="top", value="M", confirmed_at=NOW),)
    )

    result = rig.turn("find me a linen shirt")

    assert "linen shirt" in result.text and "M" in result.text
    assert "drop" in result.text
    [part] = _products(result)
    assert part["data"]["items"] == []


def test_a_fresh_restart_says_the_list_moved_on():
    class _Expired(FakeCatalog):
        async def search(self, query, filters, cursor=None):
            if cursor is not None:
                self.searches.append((query, filters, cursor))
                raise UpstreamError("cursor expired")
            return await super().search(query, filters, cursor)

    catalog = _Expired([_page(1, cursor="c2"), _page(2, cursor="c9")])
    rig = Rig([LINEN, MORE], catalog=catalog)
    _with_country(rig)

    rig.turn("find me a white linen shirt")
    result = rig.turn("show me more")

    assert "moved on" in result.text
    assert _products(result)[0]["data"]["cursor"] == "c9"


def test_help_says_searching_in_words_works_when_the_catalog_is_on():
    rig = Rig([Intent(kind="help")], catalog=FakeCatalog())

    result = rig.turn("what can you do?")

    assert result.text == HELP
    assert "search" in HELP and "in words" in HELP and "photo" in HELP
    assert "in words" in COMING_SOON and "next update" in COMING_SOON


def test_a_country_stated_in_the_find_is_searched_not_asked_or_saved():
    catalog = FakeCatalog([_page(1)])
    rig = Rig(
        [LINEN.model_copy(update={"facts": StatedFacts(country="GB")})],
        catalog=catalog,
    )

    result = rig.turn("find me a white linen shirt, I'm in the UK")

    assert result.text != ASK_COUNTRY
    assert catalog.searches[0][1].country == "GB"
    assert "GB" in result.text
    # saving it is the Stylist path's job
    assert rig.profile().country is None


def test_without_any_router_reading_it_asks_what_and_never_searches_the_message():
    text = "find me something like https://example.test/look " + "really " * 50
    catalog = FakeCatalog([_page(1)])
    rig = Rig([Intent(kind="find")], catalog=catalog)
    _with_country(rig)

    result = rig.turn(text)

    assert result.text == ASK_WHAT
    assert catalog.searches == []
    assert "https://" not in result.text and "really" not in result.text
    assert _products(result) == []


def test_a_search_built_from_the_typed_words_does_not_echo_the_message():
    catalog = FakeCatalog([_page(1)])
    rig = Rig([Intent(kind="find", garments=("jacket",))], catalog=catalog)
    _with_country(rig)

    result = rig.turn("jacket")

    assert catalog.searches[0][0] == "jacket"
    assert "your search" in result.text
    assert _products(result)[0]["data"]["query"] == "jacket"


def test_more_after_the_last_page_says_that_is_everything():
    catalog = FakeCatalog([_page(1, cursor=None), _page(2)])
    rig = Rig([LINEN, MORE], catalog=catalog)
    _with_country(rig)

    rig.turn("find me a white linen shirt")
    result = rig.turn("show me more")

    assert result.text == EXHAUSTED.format(what="white linen shirt")
    assert len(catalog.searches) == 1
    assert _products(result) == []


def test_a_revise_after_a_stated_country_searches_it_and_does_not_ask():
    catalog = FakeCatalog([_page(1), _page(2)])
    budget = StatedBudget(kind="max_price", max_price=Decimal(50), currency="GBP")
    cheaper = Intent(kind="revise", facts=StatedFacts(budget=budget))
    rig = Rig(
        [LINEN.model_copy(update={"facts": StatedFacts(country="GB")}), cheaper],
        catalog=catalog,
    )

    rig.turn("a white linen shirt, I'm in the UK")
    result = rig.turn("under 50")

    assert result.text != ASK_COUNTRY
    assert [s[1].country for s in catalog.searches] == ["GB", "GB"]
    assert rig.profile().country_asked_at is None


def test_finder_replies_offer_to_save_stated_facts():
    size = StatedFacts(sizes=(StatedSize(garment_class="top", value="L"),))
    offer = offer_line(size)
    assert offer is not None
    found = SHIRT_TOP.model_copy(update={"facts": size})

    results = Rig([found], catalog=FakeCatalog([_page(1)]))
    _with_country(results)
    assert results.turn("a linen shirt in L").text.endswith(f" {offer}")
    assert results.profile().sizes == ()

    empty = Rig([found], catalog=FakeCatalog([CatalogPage(products=(), cursor=None)]))
    _with_country(empty)
    assert empty.turn("a linen shirt in L").text.endswith(f" {offer}")

    asks = Rig([found], catalog=FakeCatalog([_page(1)]))
    reply = asks.turn("a linen shirt in L").text
    assert reply == f"{ASK_COUNTRY} {offer}"


def test_no_results_names_colour_and_gender():
    catalog = FakeCatalog([CatalogPage(products=(), cursor=None)])
    ask = SearchAsk(colour="white", gender="Female")
    rig = Rig([LINEN.model_copy(update={"search": ask})], catalog=catalog)
    _with_country(rig)

    result = rig.turn("a white linen shirt for women")

    assert "in white" in result.text and "for women" in result.text
    assert "drop" in result.text


def test_no_results_with_only_the_country_suggests_rewording():
    catalog = FakeCatalog([CatalogPage(products=(), cursor=None)])
    rig = Rig([LINEN], catalog=catalog)
    _with_country(rig)

    result = rig.turn("find me a white linen shirt")

    assert result.text == NONE_FOUND_PLAIN.format(
        what="white linen shirt", country="US"
    )
    assert "drop" not in result.text


def test_named_fragrance_forget_preserves_other_profile_facts():
    from coolhunter_api.domain.fragrance_quiz import FragranceAnswers, derive_affinities
    from coolhunter_api.domain.profile import FragranceFact

    rig = Rig(
        [
            Intent(kind="profile", facts=MIXED_FACTS),
            Intent(kind="forget", facts=StatedFacts(forget=("fragrance",))),
        ]
    )
    rig.turn(MIXED)
    answers = FragranceAnswers(
        version=1,
        notes=("citrus",),
        moods=("unsure",),
        impressions=("unsure",),
        occasions=("unsure",),
        projection="unsure",
    )
    fragrance = FragranceFact(
        version=1, confirmed_at=NOW, preferences=derive_affinities(answers, ())
    )
    asyncio.run(rig.profiles.save(USER, rig.profile().set(fragrance, NOW)))
    rig.turn("forget my fragrance quiz")
    assert rig.profile().fragrance is None
    assert rig.profile().budget is not None
    assert rig.profile().forget_asked_at is None


# --- the model-led shopper's progressive enrichment through the entry point


def _agent_rig(steps, catalog):
    import dataclasses

    from coolhunter_api.infrastructure.shopper_agent import LangGraphShopperAgent
    from coolhunter_api.testing import InMemoryHuntStore
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage
    from langgraph.checkpoint.memory import InMemorySaver

    class Scripted(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    def message(i, step):
        if isinstance(step, str):
            return AIMessage(step)
        return AIMessage(
            "",
            tool_calls=[
                {"name": step[0], "args": step[1], "id": f"c{i}", "type": "tool_call"}
            ],
        )

    model = Scripted(messages=iter([message(i, s) for i, s in enumerate(steps)]))
    rig = Rig(catalog=catalog)
    rig.deps = dataclasses.replace(
        rig.deps,
        agent=LangGraphShopperAgent(
            chat=lambda: model,
            profiles=rig.profiles,
            hunts=InMemoryHuntStore(),
            clock=FakeClock(NOW),
            checkpointer=InMemorySaver(),
            find_products=FindProducts(catalog),
            prompt="test shopper",
        ),
    )
    return rig


def test_a_country_answer_saves_the_profile_and_shows_the_resumed_results():
    catalog = FakeCatalog([_page(1)])
    rig = _agent_rig(
        [
            (
                "search_garment",
                {"description": "leather jacket", "garment_class": "outer"},
            ),
            "Which country should it ship to?",
            (
                "save_profile_facts",
                {
                    "facts": {"country": "CA"},
                    "evidence": [{"field": "country", "literal_text": "Canada"}],
                },
            ),
            "Here are some that ship to Canada. Men's or women's?",
        ],
        catalog,
    )
    first = rig.turn("I'm looking for a leather jacket")
    assert first.text == "Which country should it ship to?"
    assert not [p for p in first.parts if p["type"] == "data-products"]
    second = rig.turn("Canada")
    kinds = [p["type"] for p in second.parts]
    assert "data-products" in kinds and "data-profile" in kinds
    # the agent's search part has the same shape as the routed graph's
    [products] = [p for p in second.parts if p["type"] == "data-products"]
    assert set(products["data"]) == PART_KEYS
    assert products["data"]["search_title"] == "leather jacket"
    assert rig.profile().country.code == "CA"
    assert rig.profile().currency.code == "CAD"
    # the resumed search shipped to the saved country
    assert catalog.searches[-1][1].country == "CA"


@pytest.mark.parametrize(
    ("later", "checked"),
    [(timedelta(hours=24), True), (timedelta(hours=24, seconds=1), False)],
    ids=["at-24h", "past-24h"],
)
def test_a_budget_waits_a_day_for_its_currency_answer(later, checked):
    rig = Rig(
        [Intent(kind="profile", facts=UNDER_80), Intent(kind="help")],
        classifier=ScriptedClassifier(confirms=[True]),
    )
    rig.turn("keep it under 80")

    rig.turn("cad", now=NOW + later)

    # past a day the router no longer reads the reply as the currency answer
    assert bool(rig.classifier.calls) is checked


def test_named_fragrance_forget_clears_the_stated_scents_too():
    from coolhunter_api.domain.profile import ScentNote, ScentsFact

    rig = Rig(
        [
            Intent(kind="profile", facts=MIXED_FACTS),
            Intent(kind="forget", facts=StatedFacts(forget=("fragrance",))),
        ]
    )
    rig.turn(MIXED)
    scents = ScentsFact(liked=(ScentNote(note="rose"),), confirmed_at=NOW)
    asyncio.run(rig.profiles.save(USER, rig.profile().set(scents, NOW)))
    rig.turn("forget my fragrance")
    assert rig.profile().scents is None
    assert rig.profile().budget is not None


def test_named_fragrance_forget_clears_quiz_and_scents_when_both_exist():
    from coolhunter_api.domain.fragrance_quiz import FragranceAnswers, derive_affinities
    from coolhunter_api.domain.profile import FragranceFact, ScentNote, ScentsFact

    rig = Rig([Intent(kind="forget", facts=StatedFacts(forget=("fragrance",)))])
    answers = FragranceAnswers(
        version=1,
        notes=("citrus",),
        moods=("unsure",),
        impressions=("unsure",),
        occasions=("unsure",),
        projection="unsure",
    )
    both = (
        Profile()
        .set(
            FragranceFact(
                version=1, confirmed_at=NOW, preferences=derive_affinities(answers, ())
            ),
            NOW,
        )
        .set(ScentsFact(liked=(ScentNote(note="rose"),), confirmed_at=NOW), NOW)
    )
    asyncio.run(rig.profiles.save(USER, both))
    rig.turn("forget my fragrance")
    assert rig.profile().fragrance is None and rig.profile().scents is None


# --- the fragrances part

FRAGRANCE_KEYS = {
    "v",
    "kind",
    "search_id",
    "title",
    "items",
    "taste_used",
    "generic",
    "relaxed",
    "nothing_matched",
}
RESULT_ITEM_KEYS = {"id", "house", "name", "concentration", "reasons", "status"}


def _results_fragrance():
    return {
        "v": 1,
        "kind": "results",
        "search_id": "",
        "title": "Fragrance picks",
        "items": [
            {
                "id": "p1",
                "house": "Maison",
                "name": "Name",
                "concentration": "EDP",
                "reasons": ["matches the bergamot you like"],
                "status": "found",
            }
        ],
        "taste_used": ["the scents you told us"],
        "generic": False,
        "relaxed": False,
        "nothing_matched": False,
    }


def test_a_reply_with_a_fragrance_part_emits_it_after_the_products_parts():
    reply = ShopperReply(text="Here.", fragrances=(_results_fragrance(),))
    rig = Rig(shopper=StubShopper(reply))

    result = rig.turn("something fresh")

    kinds = [p["type"] for p in result.parts]
    assert kinds == ["data-fragrances"]
    [part] = _parts(result, "data-fragrances")
    assert re.fullmatch(r"[0-9a-f]{32}", part["data"]["search_id"])
    assert part["data"]["items"][0]["id"] == "p1"


def test_each_fragrance_part_gets_its_own_search_id():
    reply = ShopperReply(
        text="Here.", fragrances=(_results_fragrance(), _results_fragrance())
    )
    result = Rig(shopper=StubShopper(reply)).turn("two")
    ids = [p["data"]["search_id"] for p in _parts(result, "data-fragrances")]
    assert len(set(ids)) == 2


def test_a_reply_with_no_fragrance_part_emits_none():
    result = Rig(shopper=StubShopper(ShopperReply(text="Hi."))).turn("hello")
    assert _parts(result, "data-fragrances") == []


def test_a_stored_fragrance_part_holds_only_the_planned_keys():
    compare = {
        "v": 1,
        "kind": "compare",
        "search_id": "",
        "title": "Comparing 2 fragrances",
        "items": [
            {
                "id": f"p{n}",
                "house": "Maison",
                "name": "Name",
                "concentration": None,
                "reasons": [],
                "status": "found",
                "conflicts": [],
            }
            for n in (1, 2)
        ],
    }
    reply = ShopperReply(text="Here.", fragrances=(_results_fragrance(), compare))
    result = Rig(shopper=StubShopper(reply)).turn("go")
    results, compared = [p["data"] for p in _parts(result, "data-fragrances")]
    assert set(results) == FRAGRANCE_KEYS
    assert all(set(i) == RESULT_ITEM_KEYS for i in results["items"])
    assert set(compared) == {"v", "kind", "search_id", "title", "items"}
    assert all(set(i) == RESULT_ITEM_KEYS | {"conflicts"} for i in compared["items"])
