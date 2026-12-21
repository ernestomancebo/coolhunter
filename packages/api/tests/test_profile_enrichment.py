"""Progressive enrichment: which one question to ask, and which stated facts to keep."""

from datetime import timedelta
from decimal import Decimal

import pytest
from coolhunter_api.application.ports import StatedBudget, StatedFacts, StatedSize
from coolhunter_api.application.profile_enrichment import (
    PendingGarmentSearch,
    ProfileFactBatch,
    ProfileGap,
    StatedEvidence,
    apply_confirmed_batch,
    next_gap,
    unsupported,
    waiting_amount,
)
from coolhunter_api.domain.catalog import GarmentRequest
from coolhunter_api.domain.clothing_preferences import (
    ClothingChoice,
    ClothingPreferenceChange,
)
from coolhunter_api.domain.profile import (
    PENDING_BUDGET_LIFETIME,
    ColourFact,
    CountryFact,
    CurrencyFact,
    Profile,
    Season,
    SizeFact,
)
from coolhunter_api.testing import NOW


def pending(request: GarmentRequest, **kwargs) -> PendingGarmentSearch:
    return PendingGarmentSearch(request=request, last=None, question=None, **kwargs)


JACKET = GarmentRequest(description="leather jacket", garment_class="outer")
jacket_pending = pending(JACKET)
jacket_pending_with_black = pending(JACKET.model_copy(update={"colour": "black"}))
declined_budget_pending = pending(
    JACKET.model_copy(update={"colour": "black"}), suppressed=frozenset({"budget"})
)

canada = Profile().set(CountryFact(code="CA", confirmed_at=NOW), NOW)
canada_mens = canada.model_copy(
    update={
        "clothing_preferences": canada.clothing_preferences.model_copy(
            update={"department": "mens", "department_confirmed_at": NOW}
        )
    }
)
canada_mens_medium = canada_mens.set(
    SizeFact(garment_class="outer", value="M", notation="letter", confirmed_at=NOW),
    NOW,
)


# --- next_gap


def test_the_brief_order_country_then_department_then_size():
    assert (
        next_gap(Profile(), jacket_pending, search_succeeded=False, now=NOW).field
        == "country"
    )
    assert (
        next_gap(canada, jacket_pending, search_succeeded=True, now=NOW).field
        == "department"
    )
    gap = next_gap(canada_mens, jacket_pending, search_succeeded=True, now=NOW)
    assert gap == ProfileGap(field="size", garment_class="outer", required=False)
    assert (
        next_gap(
            canada_mens_medium,
            jacket_pending_with_black,
            search_succeeded=True,
            now=NOW,
        ).field
        != "size"
    )
    assert (
        next_gap(
            canada_mens_medium, declined_budget_pending, search_succeeded=True, now=NOW
        )
        is None
    )


def test_country_is_required_and_comes_before_anything_else():
    gap = next_gap(Profile(), jacket_pending, search_succeeded=False, now=NOW)
    assert gap == ProfileGap(field="country", garment_class=None, required=True)


def test_a_country_stated_for_the_search_needs_no_question():
    travel = pending(JACKET.model_copy(update={"country": "FR"}))
    assert next_gap(Profile(), travel, search_succeeded=False, now=NOW) is None


def test_a_price_cap_with_no_currency_asks_for_the_currency_first():
    capped = pending(JACKET.model_copy(update={"max_price": Decimal(80)}))
    # no country either: the country comes first
    assert (
        next_gap(Profile(), capped, search_succeeded=False, now=NOW).field == "country"
    )
    us = Profile().set(CountryFact(code="US", confirmed_at=NOW), NOW)
    uncapped_currency = pending(
        GarmentRequest(description="coat", country="US", max_price=Decimal(80))
    )
    # the destination's currency is not the cap's: a cap needs its own
    assert (
        next_gap(us, uncapped_currency, search_succeeded=False, now=NOW).field
        == "currency"
    )


def test_optional_questions_wait_for_results():
    assert next_gap(canada, jacket_pending, search_succeeded=False, now=NOW) is None


def test_a_saved_gender_answers_the_department_question():
    from coolhunter_api.domain.profile import GenderFact

    gendered = canada.set(GenderFact(value="female", confirmed_at=NOW), NOW)
    assert (
        next_gap(gendered, jacket_pending, search_succeeded=True, now=NOW).field
        == "size"
    )


def test_no_size_question_without_a_garment_class():
    vague = pending(GarmentRequest(description="something nice"))
    assert (
        next_gap(canada_mens, vague, search_succeeded=True, now=NOW).field == "colour"
    )


def test_a_colour_season_stands_in_for_a_colour_question_and_style_is_asked():
    seasoned = canada_mens_medium.set(
        ColourFact(season=Season.DEEP_WINTER, confirmed_at=NOW), NOW
    )
    assert (
        next_gap(seasoned, jacket_pending, search_succeeded=True, now=NOW).field
        == "style"
    )


def test_a_liked_colour_answers_the_colour_question():
    from coolhunter_api.domain.clothing_preferences import apply_clothing_change

    likes = canada_mens_medium.model_copy(
        update={
            "clothing_preferences": apply_clothing_change(
                canada_mens_medium.clothing_preferences,
                ClothingPreferenceChange(
                    upsert=(
                        ClothingChoice(
                            category="colour", value="black", polarity="like"
                        ),
                    )
                ),
                NOW,
            )
        }
    )
    # taste is known: the budget is all that is left to offer
    assert (
        next_gap(likes, jacket_pending, search_succeeded=True, now=NOW).field
        == "budget"
    )


def test_suppressed_questions_are_skipped():
    declined = pending(JACKET, suppressed=frozenset({"department"}))
    assert next_gap(canada, declined, search_succeeded=True, now=NOW).field == "size"


def test_the_budget_is_offered_last_and_never_once_saved():
    from coolhunter_api.domain.profile import BudgetPreference

    gap = next_gap(
        canada_mens_medium, jacket_pending_with_black, search_succeeded=True, now=NOW
    )
    assert gap == ProfileGap(field="budget", garment_class=None, required=False)
    budgeted = canada_mens_medium.set(
        BudgetPreference(
            kind="max_price", max_price=Decimal(300), currency="CAD", confirmed_at=NOW
        ),
        NOW,
    )
    assert (
        next_gap(budgeted, jacket_pending_with_black, search_succeeded=True, now=NOW)
        is None
    )


def test_a_search_for_someone_else_asks_nothing_personal():
    gift = pending(JACKET.model_copy(update={"scope": "other"}))
    assert next_gap(canada, gift, search_succeeded=True, now=NOW) is None
    # the destination is still needed to search at all
    assert next_gap(Profile(), gift, search_succeeded=False, now=NOW).field == "country"


def test_pending_state_round_trips_through_json():
    state = PendingGarmentSearch(
        request=JACKET,
        last=None,
        question=ProfileGap(field="size", garment_class="outer", required=False),
        suppressed=frozenset({"budget"}),
    )
    assert PendingGarmentSearch.model_validate(state.model_dump(mode="json")) == state


# --- evidence


def batch(evidence, scope="self", clothing=None, **facts):
    return ProfileFactBatch(
        facts=StatedFacts(**facts),
        clothing=clothing,
        scope=scope,
        evidence=tuple(StatedEvidence(field=f, literal_text=t) for f, t in evidence),
    )


def test_a_country_answer_with_its_literal_span_is_supported():
    proposal = batch([("country", "Canada")], country="CA")
    assert unsupported(proposal, "Canada", question=None) == ()


def test_a_fact_without_evidence_is_unsupported():
    assert unsupported(batch([], country="CA"), "Canada", question=None) == ("country",)


def test_evidence_must_be_in_the_latest_message():
    proposal = batch([("country", "Canada")], country="CA")
    assert unsupported(proposal, "I'd like a jacket", question=None) == ("country",)


def test_evidence_matches_whole_words_only():
    medium = ProfileGap(field="size", garment_class="outer", required=False)
    proposal = batch(
        [("size", "m")], sizes=(StatedSize(garment_class="outer", value="M"),)
    )
    # the "m" of "I'm" is no size
    assert unsupported(proposal, "I'm not sure", question=medium) == ("size",)


def test_a_span_with_punctuation_the_message_lacks_at_its_ends_is_still_said():
    # a model copies "I prefer black." from "Medium. I prefer black"
    black = ClothingPreferenceChange(
        upsert=(ClothingChoice(category="colour", value="black", polarity="like"),)
    )
    proposal = batch([("colour", "I prefer black.")], clothing=black)
    assert unsupported(proposal, "Medium. I prefer black", question=None) == ()
    canada = batch([("country", '"Canada!"')], country="CA")
    assert unsupported(canada, "Canada", question=None) == ()
    # the words themselves still have to be there
    assert unsupported(
        batch([("country", "Canada.")], country="CA"), "Can", question=None
    ) == ("country",)


def test_a_size_needs_its_class_in_the_message_or_a_pending_size_question():
    proposal = batch(
        [("size", "medium")], sizes=(StatedSize(garment_class="outer", value="M"),)
    )
    assert unsupported(proposal, "I'm a medium", question=None) == ("size",)
    asked = ProfileGap(field="size", garment_class="outer", required=False)
    assert unsupported(proposal, "Medium", question=asked) == ()
    assert unsupported(proposal, "medium in jackets", question=None) == ()
    other_class = ProfileGap(field="size", garment_class="pants", required=False)
    assert unsupported(proposal, "Medium", question=other_class) == ("size",)


def test_a_size_value_must_be_what_was_said():
    asked = ProfileGap(field="size", garment_class="outer", required=False)
    proposal = batch(
        [("size", "Medium")], sizes=(StatedSize(garment_class="outer", value="L"),)
    )
    assert unsupported(proposal, "Medium", question=asked) == ("size",)


def test_a_department_must_match_its_words():
    good = batch(
        [("department", "Men's")],
        clothing=ClothingPreferenceChange(set_department="mens"),
    )
    assert unsupported(good, "Men's", question=None) == ()
    wrong = batch(
        [("department", "Men's")],
        clothing=ClothingPreferenceChange(set_department="womens"),
    )
    assert unsupported(wrong, "Men's", question=None) == ("department",)


def test_a_colour_preference_needs_its_colour_in_the_span():
    black = ClothingPreferenceChange(
        upsert=(ClothingChoice(category="colour", value="black", polarity="like"),)
    )
    assert (
        unsupported(
            batch([("colour", "I prefer black")], clothing=black),
            "Medium. I prefer black",
            question=None,
        )
        == ()
    )
    assert unsupported(
        batch([("colour", "I prefer")], clothing=black),
        "Medium. I prefer black",
        question=None,
    ) == ("colour",)


def test_the_season_clearing_and_forgetting_are_never_proposed_here():
    assert "season" in unsupported(
        batch([("season", "winter")], season="Deep Winter"), "winter", question=None
    )
    clear = batch([("colour", "forget")], clothing=ClothingPreferenceChange(clear=True))
    assert unsupported(clear, "forget all that", question=None) != ()
    assert "forget" in unsupported(
        batch([("budget", "forget")], forget=("budget",)),
        "forget it",
        question=None,
    )


def test_a_personal_fact_during_a_search_for_someone_else_is_refused():
    proposal = batch([("country", "Canada")], country="CA")
    assert unsupported(proposal, "Canada", question=None, scope="other") == ("country",)


def test_a_search_scoped_batch_needs_no_evidence():
    proposal = batch([], scope="search", country="FR")
    assert unsupported(proposal, "ship it to France this time", question=None) == ()


# --- applying


def test_a_confirmed_country_brings_its_usual_currency_as_an_editable_default():
    saved = apply_confirmed_batch(
        Profile(), batch([("country", "Canada")], country="CA"), NOW
    )
    assert saved.country.code == "CA"
    assert saved.currency.code == "CAD"


def test_an_explicit_currency_wins_over_the_default():
    chosen = Profile().set(CurrencyFact(code="USD", confirmed_at=NOW), NOW)
    saved = apply_confirmed_batch(
        chosen, batch([("country", "Canada")], country="CA"), NOW
    )
    assert saved.currency.code == "USD"
    stated = apply_confirmed_batch(
        Profile(),
        batch(
            [("country", "Canada"), ("currency", "EUR")], country="CA", currency="EUR"
        ),
        NOW,
    )
    assert stated.currency.code == "EUR"


def test_sizes_and_preferences_are_saved_together():
    later = NOW + timedelta(minutes=1)
    saved = apply_confirmed_batch(
        canada_mens,
        batch(
            [("size", "Medium"), ("colour", "black")],
            sizes=(StatedSize(garment_class="outer", value="M"),),
            clothing=ClothingPreferenceChange(
                upsert=(
                    ClothingChoice(category="colour", value="black", polarity="like"),
                )
            ),
        ),
        later,
    )
    assert saved.size_for("outer").value == "M"
    assert saved.clothing_preferences.department == "mens"
    assert [c.value for c in saved.clothing_preferences.choices] == ["black"]


def test_a_search_scoped_batch_changes_nothing_persistent():
    proposal = batch([], scope="search", country="FR")
    assert apply_confirmed_batch(canada, proposal, NOW) == canada


@pytest.mark.parametrize("field", ["country", "size", "department", "colour"])
def test_evidence_field_names_are_typed(field):
    assert StatedEvidence(field=field, literal_text="x").field == field


# --- fix round 1: the span must agree with the value, and a third party is not you


@pytest.mark.parametrize(
    ("field", "span", "facts"),
    [
        ("country", "Canada", {"country": "US"}),
        ("currency", "euros", {"currency": "USD"}),
        ("gender", "a", {"gender": "male"}),
        ("gender", "I'm a woman", {"gender": "male"}),
        ("match", "something similar", {"match": "exact"}),
    ],
    ids=["country", "currency", "gender-one-letter", "gender-wrong", "match"],
)
def test_a_span_that_disagrees_with_its_value_is_refused(field, span, facts):
    proposal = batch([(field, span)], **facts)
    assert unsupported(proposal, f"{span} please", question=None) == (field,)


@pytest.mark.parametrize(
    ("field", "span", "facts"),
    [
        ("country", "Canada", {"country": "CA"}),
        ("country", "the UK", {"country": "GB"}),
        ("country", "USA", {"country": "US"}),
        ("country", "CA", {"country": "CA"}),
        ("currency", "euros", {"currency": "EUR"}),
        ("currency", "CAD", {"currency": "CAD"}),
        ("gender", "I'm a woman", {"gender": "female"}),
        ("gender", "non-binary", {"gender": "non-binary"}),
        ("match", "the exact one", {"match": "exact"}),
        ("match", "something similar", {"match": "style"}),
    ],
)
def test_a_span_that_states_its_value_is_supported(field, span, facts):
    proposal = batch([(field, span)], **facts)
    assert unsupported(proposal, f"{span} please", question=None) == ()


@pytest.mark.parametrize(
    "message",
    [
        "a jacket for my brother, size L",
        "it's a gift, size L",
        "size L, it's for him",
        "he wears a size L",
        "a present for my wife, size L",
    ],
)
def test_a_message_that_names_a_third_party_is_not_about_the_shopper(message):
    from coolhunter_api.application.profile_enrichment import names_someone_else

    assert names_someone_else(message)


@pytest.mark.parametrize(
    "message",
    [
        "I'm a size L in jackets",
        "Medium. I prefer black",
        "Canada",
        "I shop men's",
        "I'm looking for a leather jacket for myself",
        "for me, size L",
    ],
)
def test_first_person_statements_are_the_shoppers_own(message):
    from coolhunter_api.application.profile_enrichment import names_someone_else

    assert not names_someone_else(message)


def test_the_reviewers_probe_is_refused_for_scope():
    proposal = batch(
        [("size", "size L")], sizes=(StatedSize(garment_class="outer", value="L"),)
    )
    message = "a jacket for my brother, size L"
    assert unsupported(proposal, message, question=None) == ("size",)


# --- a budget stated over two messages


def _waiting_budget():
    """The profile after "my budget is 80 dollars": the amount waits for its currency."""
    stated = batch(
        [("budget", "80 dollars")], budget=StatedBudget(kind="max_price", max_price=80)
    )
    assert unsupported(stated, "my budget is 80 dollars", question=None) == ()
    profile = apply_confirmed_batch(Profile(), stated, NOW)
    assert profile.budget is None and profile.pending_budget is not None
    return profile


def test_the_currency_answer_completes_a_budget_waiting_for_it():
    profile = _waiting_budget()
    answer = batch([("currency", "US dollars")], currency="USD")
    assert unsupported(answer, "US dollars", question=None) == ()
    done = apply_confirmed_batch(profile, answer, NOW)
    assert done.budget is not None
    assert (done.budget.max_price, done.budget.currency) == (Decimal(80), "USD")
    assert done.pending_budget is None


def test_the_waiting_amount_backs_a_budget_restated_with_its_currency():
    restated = batch(
        [("budget", "US dollars")],
        budget=StatedBudget(kind="max_price", max_price=80, currency="USD"),
    )
    assert unsupported(restated, "US dollars", question=None) == ("budget",)
    assert unsupported(restated, "US dollars", question=None, waiting=Decimal(80)) == ()
    assert unsupported(restated, "US dollars", question=None, waiting=Decimal(90)) == (
        "budget",
    )


# --- a budget's currency must be stated


def _budget(price, currency=None):
    return StatedBudget(kind="max_price", max_price=price, currency=currency)


def test_a_guessed_currency_for_bare_dollars_is_refused():
    guessed = batch([("budget", "80 dollars")], budget=_budget(80, "USD"))
    assert unsupported(guessed, "my budget is 80 dollars", question=None) == ("budget",)


@pytest.mark.parametrize(
    ("message", "span", "code"),
    [
        ("my budget is 80 euros", "80 euros", "EUR"),
        ("80 US dollars", "80 US dollars", "USD"),
        ("80 GBP max", "80 GBP", "GBP"),
    ],
)
def test_a_budget_currency_the_message_names_is_kept(message, span, code):
    stated = batch([("budget", span)], budget=_budget(80, code))
    assert unsupported(stated, message, question=None) == ()


def test_the_waiting_amount_needs_the_currency_stated_in_the_message():
    restated = batch([("budget", "medium")], budget=_budget(80, "USD"))
    message = "actually I'm a medium in tops"
    assert unsupported(restated, message, question=None, waiting=Decimal(80)) == (
        "budget",
    )


def test_a_size_cannot_complete_a_waiting_budget():
    profile = _waiting_budget()
    sized = batch([("budget", "size 38")], budget=_budget(80, "USD"))
    assert unsupported(sized, "size 38", question=None, waiting=Decimal(80)) == (
        "budget",
    )
    # and a currency the message does not name is refused before it is applied
    none_named = batch([("currency", "size 38")], currency="USD")
    assert unsupported(none_named, "size 38", question=None) == ("currency",)
    assert profile.budget is None


def test_a_waiting_budget_older_than_a_day_is_not_completed():
    profile = _waiting_budget()
    answer = batch([("currency", "US dollars")], currency="USD")
    later = NOW + PENDING_BUDGET_LIFETIME + timedelta(minutes=1)
    done = apply_confirmed_batch(profile, answer, later)
    assert done.budget is None
    assert waiting_amount(profile, later) is None
    assert waiting_amount(profile, NOW + timedelta(hours=1)) == Decimal(80)


def test_a_different_amount_does_not_complete_the_waiting_one():
    message = "I have 500 euros for the trip"
    restated = batch([("budget", "500 euros")], budget=_budget(80, "EUR"))
    assert unsupported(restated, message, question=None, waiting=Decimal(80)) == (
        "budget",
    )
    # nor does the currency alone, which would complete the waiting 80
    currency = batch([("currency", "500 euros")], currency="EUR")
    assert unsupported(currency, message, question=None, waiting=Decimal(80)) == (
        "currency",
    )
    # the amount they did say stays a budget of its own
    own = batch([("budget", "500 euros")], budget=_budget(500, "EUR"))
    assert unsupported(own, message, question=None, waiting=Decimal(80)) == ()
    # and with no amount in the message the currency completes it
    plain = batch([("currency", "euros")], currency="EUR")
    assert unsupported(plain, "euros", question=None, waiting=Decimal(80)) == ()


def _waiting_since(stated_at):
    from coolhunter_api.domain.profile import PendingBudget

    return Profile().await_currency(
        PendingBudget(kind="max_price", max_price=Decimal(80), stated_at=stated_at)
    )


def test_the_budget_question_comes_back_once_the_waiting_amount_expires():
    from coolhunter_api.domain.clothing_preferences import apply_clothing_change

    choices = apply_clothing_change(
        canada_mens_medium.clothing_preferences,
        ClothingPreferenceChange(
            upsert=(ClothingChoice(category="colour", value="black", polarity="like"),)
        ),
        NOW,
    )
    known = canada_mens_medium.model_copy(update={"clothing_preferences": choices})
    waiting = known.await_currency(_waiting_since(NOW).pending_budget)
    at_limit = NOW + PENDING_BUDGET_LIFETIME
    past = at_limit + timedelta(seconds=1)
    assert (
        next_gap(waiting, jacket_pending, search_succeeded=True, now=at_limit) is None
    )
    gap = next_gap(waiting, jacket_pending, search_succeeded=True, now=past)
    assert gap is not None and gap.field == "budget"


def test_an_expired_waiting_amount_is_dropped_by_the_next_save():
    stale = _waiting_since(NOW)
    later = NOW + PENDING_BUDGET_LIFETIME + timedelta(seconds=1)
    answer = batch([("currency", "US dollars")], currency="USD")
    done = apply_confirmed_batch(stale, answer, later)
    assert done.budget is None and done.pending_budget is None
    assert done.currency is not None and done.currency.code == "USD"
    at_limit = apply_confirmed_batch(stale, answer, NOW + PENDING_BUDGET_LIFETIME)
    assert at_limit.budget is not None and at_limit.budget.currency == "USD"
