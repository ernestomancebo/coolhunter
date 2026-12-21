import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from coolhunter_api.application.facts import (
    ASK_CURRENCY,
    FactsTurn,
    apply_stated,
    missing_line,
    offer_line,
    settled_line,
    summary_line,
)
from coolhunter_api.application.ports import (
    Intent,
    StatedBudget,
    StatedFacts,
    StatedMeasurements,
    StatedSize,
    StylistReply,
)
from coolhunter_api.domain.profile import (
    BudgetPreference,
    CountryFact,
    CurrencyFact,
    GenderFact,
    MatchPreference,
    Measurements,
    PendingBudget,
    Profile,
    Season,
    SizeFact,
)
from coolhunter_api.platform.errors import ChatFailed
from coolhunter_api.testing import (
    NOW,
    USER,
    FakeClock,
    InMemoryProfileStore,
    ScriptedStylist,
)
from pydantic import ValidationError

THEN = datetime(2026, 1, 1, tzinfo=UTC)


def _profile():
    return (
        Profile()
        .set(SizeFact(garment_class="top", value="M", confirmed_at=THEN), THEN)
        .set(Measurements(height_cm=170, waist_cm=72, confirmed_at=THEN), THEN)
        .set(
            BudgetPreference(
                kind="max_price",
                max_price=Decimal(80),
                currency="EUR",
                confirmed_at=THEN,
            ),
            THEN,
        )
    )


# --- stated facts


def test_stated_facts_are_checked_against_the_profile_rules():
    with pytest.raises(ValidationError):
        StatedSize(garment_class="spacesuit", value="M")
    with pytest.raises(ValidationError):
        StatedMeasurements()
    with pytest.raises(ValidationError):
        StatedMeasurements(height_cm=Decimal(20))
    with pytest.raises(ValidationError):
        StatedBudget(kind="max_price", currency="EUR")
    budget = StatedBudget(kind="max_price", max_price=80, currency="eur")
    assert budget.fact(NOW).currency == "EUR"
    with pytest.raises(ValidationError):
        StatedBudget(kind="max_price", max_price=80, currency="dollars")


def test_a_stated_budget_may_leave_the_currency_out():
    budget = StatedBudget(kind="max_price", max_price=80)
    assert budget.currency is None
    assert budget.pending(NOW) == PendingBudget(
        kind="max_price", max_price=Decimal(80), stated_at=NOW
    )
    assert budget.fact(NOW, currency="cad").currency == "CAD"
    with pytest.raises(ValueError):
        budget.fact(NOW)
    with pytest.raises(ValidationError):
        StatedBudget(kind="max_price")


def test_stated_facts_know_when_they_are_empty():
    assert StatedFacts().is_empty
    assert not StatedFacts(forget=("budget",)).is_empty
    assert not StatedFacts(match="exact").is_empty


# --- apply_stated


def test_apply_sets_new_facts_confirmed_now():
    facts = StatedFacts(
        sizes=(StatedSize(garment_class="pants", value="32/32"),),
        budget=StatedBudget(kind="middle_band", currency="usd"),
        match="style",
        season=Season.SOFT_AUTUMN,
    )
    profile = apply_stated(_profile(), facts, NOW)
    assert profile.size_for("pants").value == "32/32"
    assert profile.size_for("pants").confirmed_at == NOW
    assert profile.size_for("top").confirmed_at == THEN
    assert profile.budget.kind == "middle_band"
    assert profile.budget.confirmed_at == NOW
    assert profile.match == MatchPreference(value="style", confirmed_at=NOW)
    assert profile.colour.season is Season.SOFT_AUTUMN


def test_apply_merges_measurements_with_the_ones_already_known():
    facts = StatedFacts(measurements=StatedMeasurements(waist_cm=Decimal(74)))
    profile = apply_stated(_profile(), facts, NOW)
    assert profile.measurements.named() == (
        ("height", Decimal(170)),
        ("waist", Decimal(74)),
    )
    assert profile.measurements.confirmed_at == NOW


def test_apply_forgets_before_it_sets_and_confirms_last():
    facts = StatedFacts(
        forget=("sizes", "budget"),
        sizes=(StatedSize(garment_class="top", value="L"),),
        confirm=("measurements",),
    )
    profile = apply_stated(_profile(), facts, NOW)
    assert [(s.garment_class, s.value) for s in profile.sizes] == [("top", "L")]
    assert profile.budget is None
    assert profile.measurements.confirmed_at == NOW


def test_apply_forgets_one_size():
    profile = apply_stated(_profile(), StatedFacts(forget_sizes=("top", "pants")), NOW)
    assert profile.sizes == ()
    assert profile.budget is not None


UNDER_80 = StatedFacts(budget=StatedBudget(kind="max_price", max_price=Decimal(80)))


def test_a_budget_without_currency_reuses_the_profile_currency():
    profile = apply_stated(_profile(), UNDER_80, NOW)
    assert profile.budget == BudgetPreference(
        kind="max_price", max_price=Decimal(80), currency="EUR", confirmed_at=NOW
    )
    assert profile.pending_budget is None


def test_a_budget_without_currency_and_none_known_waits_for_it():
    facts = UNDER_80.model_copy(update={"match": "exact"})
    profile = apply_stated(Profile(), facts, NOW)
    assert profile.budget is None
    assert profile.pending_budget == PendingBudget(
        kind="max_price", max_price=Decimal(80), stated_at=NOW
    )
    assert profile.match.value == "exact"


def test_a_forgotten_budget_has_no_currency_to_reuse():
    facts = UNDER_80.model_copy(update={"forget": ("budget",)})
    profile = apply_stated(_profile(), facts, NOW)
    assert profile.budget is None
    assert profile.pending_budget is not None


def test_apply_nothing_changes_nothing():
    assert apply_stated(_profile(), StatedFacts(), NOW) == _profile()


def test_apply_needs_an_aware_time():
    with pytest.raises(ValueError):
        apply_stated(Profile(), StatedFacts(match="exact"), datetime(2026, 1, 1))


# --- lines


def test_summary_line_lists_the_facts_or_says_there_are_none():
    assert summary_line(_profile()) == (
        "Your profile: size M (top), height 170 cm, waist 72 cm, under 80 EUR. "
        "Change any of that?"
    )
    assert summary_line(Profile()) == "I don't have any of your details yet."


def test_summary_line_says_when_the_budget_reused_the_currency():
    assert summary_line(_profile(), reused_currency="EUR") == (
        "Your profile: size M (top), height 170 cm, waist 72 cm, under 80 EUR. "
        "I kept EUR from your earlier budget. Change any of that?"
    )


def test_offer_line_offers_only_facts_to_save():
    facts = StatedFacts(
        sizes=(StatedSize(garment_class="top", value="M"),),
        budget=StatedBudget(kind="max_price", max_price=Decimal(80), currency="USD"),
        forget=("match",),
    )
    assert offer_line(facts) == (
        "Want me to save size M (top), under 80 USD to your profile?"
    )
    assert offer_line(StatedFacts(forget=("match",))) is None
    assert offer_line(StatedFacts()) is None


def test_offer_line_words_a_budget_without_currency_plainly():
    assert offer_line(UNDER_80) == "Want me to save under 80 to your profile?"
    middle = StatedFacts(
        sizes=(StatedSize(garment_class="top", value="M"),),
        budget=StatedBudget(kind="middle_band"),
    )
    assert offer_line(middle) == (
        "Want me to save size M (top), the middle price band to your profile?"
    )


def test_missing_line_asks_for_the_currency_of_a_pending_budget():
    profile = Profile().await_currency(
        PendingBudget(kind="max_price", max_price=Decimal(80), stated_at=NOW)
    )
    assert missing_line(profile, "top", now=NOW) == (
        "One thing first: tell me your top size, which currency your budget is "
        "in, and whether you want the exact item or the same style."
    )


@pytest.mark.parametrize(
    ("profile", "garment_class", "line"),
    [
        (
            Profile(),
            None,
            (
                "One thing first: tell me your size, your budget, and whether you "
                "want the exact item or the same style."
            ),
        ),
        (
            Profile(),
            "pants",
            (
                "One thing first: tell me your pants size, your budget, and whether "
                "you want the exact item or the same style."
            ),
        ),
        (
            _profile(),
            "top",
            (
                "One thing first: tell me whether you want the exact item or the "
                "same style."
            ),
        ),
        (
            _profile(),
            "pants",
            (
                "One thing first: tell me your pants size and whether you want the "
                "exact item or the same style."
            ),
        ),
        (
            _profile().set(MatchPreference(value="exact", confirmed_at=THEN), THEN),
            "top",
            None,
        ),
    ],
)
def test_missing_line_asks_for_what_a_search_needs_in_one_line(
    profile, garment_class, line
):
    assert missing_line(profile, garment_class, now=NOW) == line


def test_missing_line_never_asks_for_the_palette():
    profile = _profile().set(MatchPreference(value="exact", confirmed_at=THEN), THEN)
    assert profile.colour is None
    assert missing_line(profile, "top", now=NOW) is None


# --- the facts turn


def _turn(agent, profiles=None):
    profiles = profiles or InMemoryProfileStore()
    return FactsTurn(profiles, agent, FakeClock(NOW)), profiles


def test_turn_saves_what_the_agent_says_and_ends_with_the_summary():
    stated = StatedFacts(sizes=(StatedSize(garment_class="top", value="M"),))
    agent = ScriptedStylist([StylistReply(text="Noted.", facts=stated)])
    turn, profiles = _turn(agent)
    intent = Intent(kind="profile", facts=stated)

    result = asyncio.run(turn(USER, "I'm a medium in tops", intent))

    assert result.changed
    assert result.text == "Noted. Your profile: size M (top). Change any of that?"
    saved = asyncio.run(profiles.load(USER))
    assert saved == result.profile
    assert saved.size_for("top").confirmed_at == NOW
    call = agent.calls[0]
    assert (call.profile, call.text, call.intent) == (
        Profile(),
        "I'm a medium in tops",
        intent,
    )


def test_turn_does_not_save_when_nothing_changes():
    profiles = InMemoryProfileStore()
    agent = ScriptedStylist([StylistReply(text="Here's what I have.")])
    turn, _ = _turn(agent, profiles)

    result = asyncio.run(
        turn(USER, "what do you know about me?", Intent(kind="profile"))
    )

    assert not result.changed
    assert profiles.saves == []
    assert result.text == (
        "Here's what I have. I don't have any of your details yet. Next, tell me "
        "your size, your budget, and whether you want the exact item or the same style."
    )


def test_a_reply_that_changes_nothing_asks_for_what_is_missing_not_for_changes():
    # "no, all good" after a summary: asking "Change any of that?" again loops forever
    profiles = InMemoryProfileStore()
    known = Profile().set(
        SizeFact(garment_class="top", value="M", confirmed_at=THEN), THEN
    )
    asyncio.run(profiles.save(USER, known))
    agent = ScriptedStylist([StylistReply(text="Great, I'll keep your sizes.")])
    turn, _ = _turn(agent, profiles)

    result = asyncio.run(turn(USER, "no, all good", Intent(kind="profile")))

    assert not result.changed
    assert "Change any of that?" not in result.text
    assert result.text == (
        "Great, I'll keep your sizes. Your profile: size M (top). Next, tell me "
        "your budget and whether you want the exact item or the same style."
    )


def test_a_reply_that_changes_nothing_on_a_complete_profile_asks_nothing():
    profiles = InMemoryProfileStore()
    complete = _profile().set(MatchPreference(value="exact", confirmed_at=THEN), THEN)
    asyncio.run(profiles.save(USER, complete))
    agent = ScriptedStylist([StylistReply(text="Great.")])
    turn, _ = _turn(agent, profiles)

    result = asyncio.run(turn(USER, "no, all good", Intent(kind="profile")))

    assert result.text == f"Great. Your profile: {complete.summary()}."


def test_turn_forgets_one_fact():
    profiles = InMemoryProfileStore()
    asyncio.run(profiles.save(USER, _profile()))
    agent = ScriptedStylist(
        [StylistReply(text="Forgotten.", facts=StatedFacts(forget=("budget",)))]
    )
    turn, _ = _turn(agent, profiles)

    result = asyncio.run(turn(USER, "forget my budget", Intent(kind="profile")))

    assert asyncio.run(profiles.load(USER)).budget is None
    assert "under 80 EUR" not in result.text


def test_scripted_stylist_echoes_the_intent_facts_by_default():
    stated = StatedFacts(match="exact")
    turn, profiles = _turn(ScriptedStylist())

    result = asyncio.run(
        turn(USER, "exact please", Intent(kind="profile", facts=stated))
    )

    assert result.profile.match.value == "exact"
    assert asyncio.run(profiles.load(USER)).match.value == "exact"


def test_turn_lets_the_agent_failure_through():
    turn, profiles = _turn(ScriptedStylist(error=ChatFailed("timeout")))
    with pytest.raises(ChatFailed):
        asyncio.run(turn(USER, "size M", Intent(kind="profile")))
    assert profiles.saves == []


# --- a budget without a currency


def _waiting_profiles(profile=None):
    profiles = InMemoryProfileStore()
    asyncio.run(profiles.save(USER, profile or Profile()))
    return profiles


def test_a_budget_without_currency_asks_which_and_saves_nothing_of_it():
    agent = ScriptedStylist([StylistReply(text="Noted.", facts=UNDER_80)])
    turn, profiles = _turn(agent)

    result = asyncio.run(turn(USER, "under 80", Intent(kind="profile", facts=UNDER_80)))

    assert result.text == f"Noted. {ASK_CURRENCY}"
    assert ASK_CURRENCY == "Which currency is that in — USD, CAD, EUR or another?"
    saved = asyncio.run(profiles.load(USER))
    assert saved.budget is None
    assert saved.pending_budget == PendingBudget(
        kind="max_price", max_price=Decimal(80), stated_at=NOW
    )
    assert not result.changed  # no Fact changed: nothing new to show


def test_a_budget_without_currency_reuses_the_known_one_and_says_so():
    agent = ScriptedStylist([StylistReply(text="Noted.", facts=UNDER_80)])
    turn, profiles = _turn(agent, _waiting_profiles(_profile()))

    result = asyncio.run(turn(USER, "under 80", Intent(kind="profile", facts=UNDER_80)))

    assert result.changed
    assert "I kept EUR from your earlier budget." in result.text
    assert asyncio.run(profiles.load(USER)).budget.confirmed_at == NOW


# stated an hour ago: a budget waits PENDING_BUDGET_LIFETIME for its currency
PENDING = Profile().await_currency(
    PendingBudget(
        kind="max_price", max_price=Decimal(80), stated_at=NOW - timedelta(hours=1)
    )
)


@pytest.mark.parametrize(
    ("text", "code"),
    [("CAD", "CAD"), ("canadian dollars", "CAD"), ("euros", "EUR"), ("€", "EUR")],
)
def test_naming_the_currency_saves_the_pending_budget_without_the_agent(text, code):
    agent = ScriptedStylist()
    turn, profiles = _turn(agent, _waiting_profiles(PENDING))

    result = asyncio.run(turn(USER, text, Intent(kind="help"), currency_answer=True))

    assert agent.calls == []
    assert result.changed
    saved = asyncio.run(profiles.load(USER))
    assert saved.budget == BudgetPreference(
        kind="max_price", max_price=Decimal(80), currency=code, confirmed_at=NOW
    )
    assert saved.pending_budget is None
    assert result.text == (
        f"Got it, {code}. Your profile: under 80 {code}. Change any of that?"
    )


@pytest.mark.parametrize("text", ["$", "dollars", "USD or CAD"])
def test_an_ambiguous_currency_asks_again(text):
    agent = ScriptedStylist()
    profiles = _waiting_profiles(PENDING)
    turn, _ = _turn(agent, profiles)

    result = asyncio.run(turn(USER, text, Intent(kind="help"), currency_answer=True))

    assert agent.calls == []
    assert not result.changed
    assert result.text.endswith(ASK_CURRENCY)
    assert asyncio.run(profiles.load(USER)) == PENDING


def test_a_currency_named_alongside_other_facts_completes_the_budget_too():
    size = StatedFacts(sizes=(StatedSize(garment_class="top", value="M"),))
    agent = ScriptedStylist([StylistReply(text="Noted.", facts=size)])
    turn, profiles = _turn(agent, _waiting_profiles(PENDING))

    asyncio.run(
        turn(USER, "CAD, and I'm an M in tops", Intent(kind="profile", facts=size))
    )

    saved = asyncio.run(profiles.load(USER))
    assert saved.budget.currency == "CAD"
    assert saved.size_for("top").value == "M"
    assert saved.pending_budget is None


def test_a_new_budget_with_its_currency_replaces_the_pending_one():
    stated = StatedFacts(
        budget=StatedBudget(kind="max_price", max_price=Decimal(60), currency="GBP")
    )
    agent = ScriptedStylist([StylistReply(text="Noted.", facts=stated)])
    turn, profiles = _turn(agent, _waiting_profiles(PENDING))

    asyncio.run(turn(USER, "under 60 GBP", Intent(kind="profile", facts=stated)))

    saved = asyncio.run(profiles.load(USER))
    assert (saved.budget.max_price, saved.budget.currency) == (Decimal(60), "GBP")
    assert saved.pending_budget is None


def test_a_message_the_classifier_did_not_take_as_the_answer_goes_to_the_agent():
    agent = ScriptedStylist([StylistReply(text="Noted.", facts=StatedFacts())])
    turn, _ = _turn(agent, _waiting_profiles(PENDING))

    # the text names a currency, but the decision is the parameter's alone
    asyncio.run(turn(USER, "CAD", Intent(kind="help")))

    assert len(agent.calls) == 1


def test_stated_country_is_saved_and_summarised():
    profile = apply_stated(_profile(), StatedFacts(country="GB"), NOW)
    assert profile.country == CountryFact(code="GB", confirmed_at=NOW)
    assert "ships to GB" in summary_line(profile)
    assert offer_line(StatedFacts(country="GB")) == (
        "Want me to save ships to GB to your profile?"
    )


def test_stated_country_clears_the_open_country_question():
    asked = _profile().ask_country(THEN)
    assert apply_stated(asked, StatedFacts(country="GB"), NOW).country_asked_at is None


def test_forget_country():
    profile = apply_stated(_profile(), StatedFacts(country="GB"), NOW).ask_country(NOW)
    forgotten = apply_stated(profile, StatedFacts(forget=("country",)), NOW)
    assert forgotten.country is None
    assert forgotten.country_asked_at is None
    assert "ships to" not in summary_line(forgotten)


def test_stating_a_gender_saves_it():
    profile = apply_stated(Profile(), StatedFacts(gender="non-binary"), NOW)
    assert profile.gender == GenderFact(value="non-binary", confirmed_at=NOW)
    with pytest.raises(ValidationError):
        StatedFacts(gender="other")


def test_stating_a_currency_saves_it():
    facts = StatedFacts(currency="EUR")
    assert facts.sets_anything
    profile = apply_stated(Profile(), facts, NOW)
    assert profile.currency == CurrencyFact(code="EUR", confirmed_at=NOW)
    with pytest.raises(ValidationError):
        StatedFacts(currency="euro")


def test_a_stated_letter_size_keeps_the_saved_number_size():
    known = Profile().set(
        SizeFact(garment_class="top", value="42", confirmed_at=THEN), THEN
    )
    facts = StatedFacts(sizes=(StatedSize(garment_class="top", value="M"),))
    sizes = apply_stated(known, facts, NOW).sizes
    assert [(s.value, s.notation) for s in sizes] == [("42", "number"), ("M", "letter")]
    again = apply_stated(
        apply_stated(known, facts, NOW),
        StatedFacts(sizes=(StatedSize(garment_class="top", value="L"),)),
        NOW,
    )
    assert [(s.value, s.notation) for s in again.sizes] == [
        ("42", "number"),
        ("L", "letter"),
    ]


def test_forgetting_gender_works():
    known = apply_stated(Profile(), StatedFacts(gender="female", currency="USD"), THEN)
    profile = apply_stated(known, StatedFacts(forget=("gender", "currency")), NOW)
    assert profile.gender is None
    assert profile.currency is None


def _stated_ago(hours: float) -> Profile:
    return Profile().await_currency(
        PendingBudget(
            kind="max_price",
            max_price=Decimal(80),
            stated_at=NOW - timedelta(hours=hours),
        )
    )


def test_a_budget_waiting_past_a_day_is_asked_for_again():
    asks_currency = "which currency your budget is in"
    assert asks_currency in missing_line(_stated_ago(24), now=NOW)
    stale = missing_line(_stated_ago(24.01), now=NOW)
    assert asks_currency not in stale and "your budget" in stale
    assert "your budget" in settled_line(_stated_ago(24.01), NOW)


def test_a_currency_does_not_complete_a_budget_that_waited_past_a_day():
    size = StatedFacts(sizes=(StatedSize(garment_class="top", value="M"),))
    agent = ScriptedStylist([StylistReply(text="Noted.", facts=size)])
    turn, profiles = _turn(agent, _waiting_profiles(_stated_ago(25)))

    asyncio.run(
        turn(USER, "CAD, and I'm an M in tops", Intent(kind="profile", facts=size))
    )

    saved = asyncio.run(profiles.load(USER))
    assert saved.budget is None
    # the stale amount is cleared on this write
    assert saved.pending_budget is None
    assert saved.size_for("top").value == "M"


def test_offer_line_still_names_the_amount_it_offers_to_keep():
    facts = StatedFacts(budget=StatedBudget(kind="max_price", max_price=Decimal(80)))
    assert "under 80" in offer_line(facts)
