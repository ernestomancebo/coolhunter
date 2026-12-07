import asyncio
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from coolhunter_api.application.facts import (
    FactsTurn,
    apply_stated,
    missing_line,
    offer_line,
    summary_line,
)
from coolhunter_api.application.ports import (
    FactsReply,
    Intent,
    StatedBudget,
    StatedFacts,
    StatedMeasurements,
    StatedSize,
)
from coolhunter_api.domain.profile import (
    BudgetPreference,
    MatchPreference,
    Measurements,
    Profile,
    Season,
    SizeFact,
)
from coolhunter_api.platform.errors import ChatFailed
from coolhunter_api.testing import (
    FakeClock,
    InMemoryProfileStore,
    ScriptedFactsAgent,
)
from pydantic import ValidationError

THEN = datetime(2026, 1, 1, tzinfo=UTC)
NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)
USER = "user-key-1"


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
    assert missing_line(profile, garment_class) == line


def test_missing_line_never_asks_for_the_palette():
    profile = _profile().set(MatchPreference(value="exact", confirmed_at=THEN), THEN)
    assert profile.colour is None
    assert missing_line(profile, "top") is None


# --- the facts turn


def _turn(agent, profiles=None):
    profiles = profiles or InMemoryProfileStore()
    return FactsTurn(profiles, agent, FakeClock(NOW)), profiles


def test_turn_saves_what_the_agent_says_and_ends_with_the_summary():
    stated = StatedFacts(sizes=(StatedSize(garment_class="top", value="M"),))
    agent = ScriptedFactsAgent([FactsReply(text="Noted.", facts=stated)])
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
    agent = ScriptedFactsAgent([FactsReply(text="Here's what I have.")])
    turn, _ = _turn(agent, profiles)

    result = asyncio.run(
        turn(USER, "what do you know about me?", Intent(kind="profile"))
    )

    assert not result.changed
    assert profiles.saves == []
    assert result.text == "Here's what I have. I don't have any of your details yet."


def test_turn_forgets_one_fact():
    profiles = InMemoryProfileStore()
    asyncio.run(profiles.save(USER, _profile()))
    agent = ScriptedFactsAgent(
        [FactsReply(text="Forgotten.", facts=StatedFacts(forget=("budget",)))]
    )
    turn, _ = _turn(agent, profiles)

    result = asyncio.run(turn(USER, "forget my budget", Intent(kind="profile")))

    assert asyncio.run(profiles.load(USER)).budget is None
    assert "under 80 EUR" not in result.text


def test_scripted_facts_agent_echoes_the_intent_facts_by_default():
    stated = StatedFacts(match="exact")
    turn, profiles = _turn(ScriptedFactsAgent())

    result = asyncio.run(
        turn(USER, "exact please", Intent(kind="profile", facts=stated))
    )

    assert result.profile.match.value == "exact"
    assert asyncio.run(profiles.load(USER)).match.value == "exact"


def test_turn_lets_the_agent_failure_through():
    turn, profiles = _turn(ScriptedFactsAgent(error=ChatFailed("timeout")))
    with pytest.raises(ChatFailed):
        asyncio.run(turn(USER, "size M", Intent(kind="profile")))
    assert profiles.saves == []
