from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from coolhunter_api.domain.fragrance_quiz import FragranceAnswers, derive_affinities
from coolhunter_api.domain.garment import CLASS_NAMES
from coolhunter_api.domain.profile import (
    FACT_KINDS,
    NEUTRALS,
    PALETTES,
    STALENESS,
    BudgetPreference,
    ColourFact,
    CountryFact,
    CurrencyFact,
    FragranceFact,
    GenderFact,
    MatchPreference,
    Measurements,
    PendingBudget,
    PersonalStyleFact,
    Profile,
    ScentNote,
    ScentsFact,
    Season,
    SizeFact,
    classify_size,
)
from coolhunter_api.domain.style_quiz import (
    QUIZ_VERSION,
    Affinity,
    Answer,
    StyleResult,
)
from pydantic import ValidationError

THEN = datetime(2026, 1, 1, tzinfo=UTC)
NOW = datetime(2026, 12, 6, tzinfo=UTC)


def _size(cls="top", value="M", at=THEN):
    return SizeFact(garment_class=cls, value=value, confirmed_at=at)


def _style(at=THEN):
    return PersonalStyleFact(
        version=QUIZ_VERSION,
        answers=(Answer(question_id="silhouette", option_ids=("a", "b")),),
        result=StyleResult(
            affinities=(
                Affinity(archetype="classic", percent=50.0),
                Affinity(archetype="elegant", percent=25.0),
            ),
            primary=("classic",),
            secondary=("elegant",),
            liked=("navy",),
            avoided=("neon",),
        ),
        confirmed_at=at,
    )


def _fragrance(at=THEN):
    answers = FragranceAnswers(
        version=1,
        notes=("citrus",),
        moods=("unsure",),
        impressions=("unsure",),
        occasions=("unsure",),
        projection="unsure",
    )
    return FragranceFact(
        version=1, confirmed_at=at, preferences=derive_affinities(answers, ())
    )


def _scents(at=THEN):
    return ScentsFact(
        liked=(ScentNote(note="bergamot", scent_class="citrus"),),
        avoided=(ScentNote(note="oud"),),
        confirmed_at=at,
    )


def _full(at=THEN):
    return (
        Profile()
        .set(_size("top", "M"), at)
        .set(_size("pants", "32/32"), at)
        .set(Measurements(height_cm=170, waist_cm=72, confirmed_at=at), at)
        .set(
            BudgetPreference(
                kind="max_price", max_price=Decimal(80), currency="EUR", confirmed_at=at
            ),
            at,
        )
        .set(MatchPreference(value="style", confirmed_at=at), at)
        .set(ColourFact(season=Season.SOFT_AUTUMN, confirmed_at=at), at)
        .set(CountryFact(code="GB", confirmed_at=at), at)
        .set(GenderFact(value="female", confirmed_at=at), at)
        .set(CurrencyFact(code="GBP", confirmed_at=at), at)
        .set(_style(at), at)
        .set(_fragrance(at), at)
        .set(_scents(at), at)
    )


# --- seasons and palettes


def test_there_are_twelve_seasons():
    assert len(Season) == 12
    assert Season.SOFT_AUTUMN == "Soft Autumn"


@pytest.mark.parametrize("season", list(Season))
def test_every_season_has_a_palette_of_unique_plain_names(season):
    names = PALETTES[season]
    assert 6 <= len(names) <= 12
    assert len(set(names)) == len(names)
    assert all(n and n == n.strip().lower() for n in names)


def test_palettes_cannot_be_changed():
    with pytest.raises(TypeError):
        PALETTES[Season.SOFT_AUTUMN] = ("red",)  # type: ignore[index]


def test_colour_fact_derives_its_palette():
    fact = ColourFact(season=Season.SOFT_AUTUMN, confirmed_at=THEN)
    assert fact.palette == PALETTES[Season.SOFT_AUTUMN]
    assert {"muted olive", "muted rust", "muted teal", "sage"} <= set(fact.palette)


@pytest.mark.parametrize("season", list(Season))
def test_every_season_has_five_neutrals(season):
    names = NEUTRALS[season]
    assert len(names) == 5
    assert len(set(names)) == 5
    assert all(n and n == n.strip().lower() for n in names)


@pytest.mark.parametrize("season", list(Season))
def test_neutrals_and_palette_never_overlap_within_a_season(season):
    assert not set(NEUTRALS[season]) & set(PALETTES[season])


def test_soft_autumn_neutrals_are_cream_taupe_mushroom_khaki_camel():
    assert NEUTRALS[Season.SOFT_AUTUMN] == (
        "cream",
        "taupe",
        "mushroom",
        "khaki",
        "camel",
    )


def test_bright_winter_neutrals_end_with_icy_gray():
    assert NEUTRALS[Season.BRIGHT_WINTER][-1] == "icy gray"


def test_colour_fact_exposes_its_neutrals():
    fact = ColourFact(season=Season.SOFT_AUTUMN, confirmed_at=THEN)
    assert fact.neutrals == NEUTRALS[Season.SOFT_AUTUMN]


# --- fact validation


def test_naive_timestamps_are_rejected():
    naive = datetime(2026, 1, 1)
    with pytest.raises(ValidationError):
        _size(at=naive)
    with pytest.raises(ValueError, match="timezone"):
        Profile().set(_size(), naive)
    with pytest.raises(ValueError, match="timezone"):
        _full().stale(naive)
    with pytest.raises(ValueError, match="timezone"):
        _full().confirm("sizes", naive)


def test_size_value_is_trimmed_and_capped(fake):
    assert _size(value="  EU 42 ").value == "EU 42"
    for bad in ("", "   ", fake.pystr(min_chars=41, max_chars=60)):
        with pytest.raises(ValidationError):
            _size(value=bad)


def test_size_class_comes_from_the_garment_classes(fake):
    for cls in CLASS_NAMES:
        assert _size(cls=cls).garment_class == cls
    with pytest.raises(ValidationError):
        _size(cls=fake.word() + "-not-a-class")


@pytest.mark.parametrize(
    "kw",
    [
        {},
        {"height_cm": 0},
        {"height_cm": -170},
        {"height_cm": 400},
        {"chest_cm": 10},
        {"waist_cm": 500},
        {"hips_cm": 0},
        {"inseam_cm": 300},
    ],
)
def test_measurements_reject_missing_or_implausible_values(kw):
    with pytest.raises(ValidationError):
        Measurements(confirmed_at=THEN, **kw)


def test_measurements_accept_plausible_values():
    m = Measurements(
        height_cm=182.5,
        chest_cm=100,
        waist_cm=84,
        hips_cm=98,
        inseam_cm=81,
        confirmed_at=THEN,
    )
    assert m.chest_cm == 100


def test_budget_max_price_needs_a_positive_price_and_a_currency():
    b = BudgetPreference(
        kind="max_price", max_price=Decimal(80), currency="eur", confirmed_at=THEN
    )
    assert b.currency == "EUR"
    for bad in (
        {"kind": "max_price", "max_price": Decimal(0), "currency": "EUR"},
        {"kind": "max_price", "max_price": Decimal(-5), "currency": "EUR"},
        {"kind": "max_price", "currency": "EUR"},
        {"kind": "middle_band", "max_price": Decimal(80), "currency": "EUR"},
        {"kind": "max_price", "max_price": Decimal(80), "currency": "euro"},
        {"kind": "middle_band", "currency": "E1"},
        {"kind": "cheap", "currency": "EUR"},
    ):
        with pytest.raises(ValidationError):
            BudgetPreference(confirmed_at=THEN, **bad)


def test_budget_middle_band_has_no_price():
    b = BudgetPreference(kind="middle_band", currency="USD", confirmed_at=THEN)
    assert b.max_price is None


# --- a budget waiting for its currency


def _pending(price=80):
    return PendingBudget(kind="max_price", max_price=Decimal(price), stated_at=NOW)


def test_a_pending_budget_has_the_price_rule_and_no_currency():
    assert _pending().max_price == Decimal(80)
    assert PendingBudget(kind="middle_band", stated_at=NOW).max_price is None
    for bad in (
        {"kind": "max_price"},
        {"kind": "max_price", "max_price": Decimal(0)},
        {"kind": "middle_band", "max_price": Decimal(80)},
        {"kind": "max_price", "max_price": Decimal(80), "currency": "EUR"},
    ):
        with pytest.raises(ValidationError):
            PendingBudget(stated_at=NOW, **bad)


def test_a_pending_budget_becomes_a_budget_once_its_currency_is_named():
    budget = _pending().with_currency("cad", NOW)
    assert budget == BudgetPreference(
        kind="max_price", max_price=Decimal(80), currency="CAD", confirmed_at=NOW
    )
    with pytest.raises(ValidationError):
        _pending().with_currency("dollars", NOW)


def test_a_pending_budget_is_not_a_fact():
    p = Profile().await_currency(_pending())
    assert p.pending_budget == _pending()
    assert p.budget is None
    assert p.summary() == ""
    assert p.is_empty


def test_saving_or_forgetting_the_budget_drops_the_pending_one():
    waiting = Profile().await_currency(_pending())
    budget = BudgetPreference(kind="middle_band", currency="EUR", confirmed_at=NOW)
    assert waiting.set(budget, NOW).pending_budget is None
    assert waiting.forget("budget").pending_budget is None
    assert waiting.forget("sizes").pending_budget == _pending()


def test_a_profile_stored_before_pending_budgets_still_loads():
    stored = _full().model_dump(mode="json")
    del stored["pending_budget"]
    assert Profile.model_validate(stored) == _full()


def test_an_open_forget_request_is_not_a_fact():
    p = Profile().ask_to_forget(NOW, "conv-1")
    assert p.summary() == ""
    assert p.is_empty


def test_an_open_forget_request_round_trips_through_json():
    p = _full().ask_to_forget(NOW, "conv-1")
    assert Profile.model_validate(p.model_dump(mode="json")) == p


def test_a_naive_forget_request_time_is_rejected():
    with pytest.raises(ValidationError):
        Profile(forget_asked_at=datetime(2026, 1, 1))


def test_a_forget_request_awaits_its_answer_for_under_ten_minutes():
    asked = _full().ask_to_forget(NOW, "conv-1")
    assert asked.forget_asked_at == NOW
    assert asked.forget_asked_in == "conv-1"
    assert asked.awaits_forget_answer(NOW + timedelta(minutes=9, seconds=59), "conv-1")
    assert not asked.awaits_forget_answer(NOW + timedelta(minutes=10), "conv-1")
    assert not _full().awaits_forget_answer(NOW, "conv-1")
    assert asked.drop_forget_request() == _full()
    with pytest.raises(ValueError, match="timezone"):
        Profile().ask_to_forget(datetime(2026, 1, 1), "conv-1")


def test_a_forget_request_awaits_its_answer_only_in_the_conversation_it_was_asked_in():
    asked = _full().ask_to_forget(NOW, "conv-1")
    assert not asked.awaits_forget_answer(NOW, "conv-2")
    # a request stored before conversations were noted is answered nowhere
    legacy = _full().model_copy(update={"forget_asked_at": NOW})
    assert not legacy.awaits_forget_answer(NOW, "conv-1")


def test_a_profile_stored_before_forget_requests_still_loads():
    stored = _full().model_dump(mode="json")
    del stored["forget_asked_at"]
    del stored["forget_asked_in"]
    assert Profile.model_validate(stored) == _full()


def test_match_preference_is_exact_or_style():
    assert MatchPreference(value="exact", confirmed_at=THEN).value == "exact"
    with pytest.raises(ValidationError):
        MatchPreference(value="similar", confirmed_at=THEN)


def test_facts_and_profiles_are_immutable():
    with pytest.raises(ValidationError):
        _size().value = "L"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        Profile().budget = None  # type: ignore[misc]


def test_a_profile_holds_one_size_per_class():
    with pytest.raises(ValidationError):
        Profile(sizes=(_size("top", "M"), _size("top", "L")))


# --- set


def test_an_empty_profile_has_no_facts():
    p = Profile()
    assert p.is_empty
    assert p.sizes == ()
    assert p.measurements is p.budget is p.match is p.colour is None


def test_set_records_each_kind_and_stamps_now():
    p = _full(at=NOW)
    assert not p.is_empty
    assert [s.value for s in p.sizes] == ["M", "32/32"]
    assert p.measurements and p.measurements.waist_cm == 72
    assert p.budget and p.budget.max_price == Decimal(80)
    assert p.match and p.match.value == "style"
    assert p.colour and p.colour.season is Season.SOFT_AUTUMN
    stamps = [s.confirmed_at for s in p.sizes] + [
        p.measurements.confirmed_at,
        p.budget.confirmed_at,
        p.match.confirmed_at,
        p.colour.confirmed_at,
    ]
    assert stamps == [NOW] * 6


def test_set_uses_now_not_the_facts_own_stamp():
    p = Profile().set(_size(at=THEN), NOW)
    assert p.sizes[0].confirmed_at == NOW


def test_set_returns_a_new_profile():
    before = Profile()
    after = before.set(_size(), NOW)
    assert before.is_empty
    assert after is not before


def test_setting_a_size_replaces_that_class_only():
    p = _full().set(_size("top", "L"), NOW)
    assert [(s.garment_class, s.value) for s in p.sizes] == [
        ("top", "L"),
        ("pants", "32/32"),
    ]


def test_setting_a_kind_again_replaces_it():
    p = _full().set(MatchPreference(value="exact", confirmed_at=NOW), NOW)
    assert p.match == MatchPreference(value="exact", confirmed_at=NOW)


# --- confirm


@pytest.mark.parametrize("kind", FACT_KINDS)
def test_confirm_refreshes_one_kind(kind):
    day = timedelta(days=1)
    windows = dict.fromkeys(FACT_KINDS, day)
    p = _full(at=THEN).confirm(kind, NOW)
    assert p.stale(NOW, windows) == tuple(k for k in FACT_KINDS if k != kind)


def test_confirm_refreshes_every_size():
    p = _full().confirm("sizes", NOW)
    assert {s.confirmed_at for s in p.sizes} == {NOW}


def test_confirm_of_a_missing_fact_changes_nothing():
    assert Profile().confirm("budget", NOW) == Profile()


# --- forget


@pytest.mark.parametrize("kind", FACT_KINDS)
def test_forget_removes_one_kind(kind):
    full = _full()
    p = full.forget(kind)
    assert getattr(p, kind) in (None, ())
    for other in (k for k in FACT_KINDS if k != kind):
        assert getattr(p, other) == getattr(full, other)


def test_forgetting_everything_leaves_an_empty_profile():
    p = _full()
    for kind in FACT_KINDS:
        p = p.forget(kind)
    assert p.is_empty


def test_forget_one_garment_class_keeps_the_others():
    p = _full().forget_size("top")
    assert [s.garment_class for s in p.sizes] == ["pants"]
    assert p.forget_size("top") == p


def test_size_for_looks_up_one_class():
    assert _full().size_for("pants") == _size("pants", "32/32")
    assert _full().size_for("skirt") is None


# --- staleness


def test_default_windows():
    assert STALENESS == {
        "sizes": timedelta(days=365),
        "measurements": timedelta(days=365),
        "budget": timedelta(days=90),
        "match": timedelta(days=180),
        "colour": None,
        "country": None,
        "gender": None,
        "currency": None,
        "personal_style": None,
        "fragrance": None,
        "scents": None,
    }


def test_nothing_is_stale_on_an_empty_profile():
    assert Profile().stale(NOW) == ()


@pytest.mark.parametrize(
    ("kind", "days"),
    [("sizes", 365), ("measurements", 365), ("budget", 90), ("match", 180)],
)
def test_a_fact_is_stale_only_past_its_window(kind, days):
    p = _full(at=THEN)
    at_window = THEN + timedelta(days=days)
    assert kind not in p.stale(at_window)
    assert kind in p.stale(at_window + timedelta(microseconds=1))


def test_colour_is_never_stale_by_default():
    assert "colour" not in _full(at=THEN).stale(THEN + timedelta(days=36500))


def test_stale_lists_kinds_in_a_fixed_order():
    p = _full(at=THEN)
    assert p.stale(THEN + timedelta(days=400)) == (
        "sizes",
        "measurements",
        "budget",
        "match",
    )


def test_one_old_size_makes_sizes_stale():
    later = THEN + timedelta(days=400)
    p = _full(at=THEN).set(_size("top", "L"), later)
    assert p.stale(later) == ("sizes", "measurements", "budget", "match")
    assert p.forget_size("pants").stale(later) == ("measurements", "budget", "match")


def test_stale_takes_its_windows_from_the_caller():
    p = _full(at=THEN)
    later = THEN + timedelta(days=2)
    windows = {
        "sizes": None,
        "measurements": None,
        "budget": timedelta(days=1),
        "match": None,
        "colour": timedelta(days=1),
    }
    assert p.stale(later, windows) == ("budget", "colour")
    # a kind left out of the windows is never stale
    assert p.stale(later, {"match": timedelta(days=1)}) == ("match",)


# --- summary


def test_summary_of_a_full_profile():
    assert _full().summary() == (
        "size M (top), size 32/32 (pants), height 170 cm, waist 72 cm, "
        "under 80 EUR, same style, Soft Autumn, ships to GB, female, prices in GBP"
    )


def test_summary_of_an_empty_profile_is_empty():
    assert Profile().summary() == ""


def test_summary_wording_for_the_other_choices():
    p = (
        Profile()
        .set(
            BudgetPreference(kind="middle_band", currency="USD", confirmed_at=NOW), NOW
        )
        .set(MatchPreference(value="exact", confirmed_at=NOW), NOW)
        .set(
            BudgetPreference(
                kind="max_price",
                max_price=Decimal("79.90"),
                currency="USD",
                confirmed_at=NOW,
            ),
            NOW,
        )
    )
    assert p.summary() == "under 79.90 USD, the exact item"
    middle = p.set(
        BudgetPreference(kind="middle_band", currency="USD", confirmed_at=NOW), NOW
    )
    assert middle.summary() == "middle price band (USD), the exact item"


# --- country


def test_country_fact_never_stale():
    p = Profile().set(CountryFact(code="GB", confirmed_at=THEN), THEN)
    assert p.stale(THEN + timedelta(days=36500)) == ()
    assert STALENESS["country"] is None


def test_country_code_is_two_capital_letters():
    for bad in ("gb", "GBR", "G", "", "G1"):
        with pytest.raises(ValidationError):
            CountryFact(code=bad, confirmed_at=THEN)


def test_profile_reads_old_json_without_country():
    stored = _full().model_dump(mode="json")
    del stored["country"]
    del stored["country_asked_at"]
    loaded = Profile.model_validate(stored)
    assert loaded.country is None
    assert loaded.country_asked_at is None


def test_setting_a_fact_clears_the_open_country_question():
    asked = Profile().ask_country(NOW)
    assert asked.country_asked_at == NOW
    assert asked.is_empty
    assert asked.set(_size(), NOW).country_asked_at is None
    assert (
        asked.set(CountryFact(code="ES", confirmed_at=NOW), NOW).country_asked_at
        is None
    )


# --- gender, currency, joined and onboarded


def test_gender_is_set_confirmed_and_forgotten():
    p = Profile().set(GenderFact(value="non-binary", confirmed_at=THEN), THEN)
    assert p.gender and p.gender.value == "non-binary"
    assert p.gender.confirmed_at == THEN
    confirmed = p.confirm("gender", NOW)
    assert confirmed.gender and confirmed.gender.confirmed_at == NOW
    assert confirmed.forget("gender").gender is None
    for bad in ("other", "Female", ""):
        with pytest.raises(ValidationError):
            GenderFact(value=bad, confirmed_at=THEN)


def test_currency_is_validated_as_an_iso_code():
    assert CurrencyFact(code="usd", confirmed_at=THEN).code == "USD"
    for bad in ("US", "USDD", "U1D", ""):
        with pytest.raises(ValidationError):
            CurrencyFact(code=bad, confirmed_at=THEN)
    p = Profile().set(CurrencyFact(code="EUR", confirmed_at=THEN), NOW)
    assert p.currency and p.currency.code == "EUR"
    assert p.confirm("currency", NOW).currency.confirmed_at == NOW
    assert p.forget("currency").currency is None


def test_gender_and_currency_never_go_stale():
    p = (
        Profile()
        .set(GenderFact(value="female", confirmed_at=THEN), THEN)
        .set(CurrencyFact(code="GBP", confirmed_at=THEN), THEN)
    )
    assert p.stale(THEN + timedelta(days=3650)) == ()


def test_a_profile_with_only_a_gender_is_not_empty():
    assert not Profile().set(GenderFact(value="male", confirmed_at=THEN), THEN).is_empty
    assert not Profile().set(CurrencyFact(code="USD", confirmed_at=THEN), THEN).is_empty


def test_joined_at_is_set_once():
    p = Profile().joined(THEN)
    assert p.joined_at == THEN
    assert p.joined(NOW).joined_at == THEN


def test_the_first_onboarded_record_wins():
    p = Profile().mark_onboarded("completed", THEN).mark_onboarded("skipped", NOW)
    assert p.onboarded and p.onboarded.outcome == "completed"
    assert p.onboarded.at == THEN


def test_joined_and_onboarded_do_not_make_a_profile_non_empty():
    p = Profile().joined(THEN).mark_onboarded("skipped", THEN)
    assert p.is_empty
    assert p.summary() == ""


def test_a_legacy_profile_json_loads_without_joined_or_onboarded():
    stored = _full().model_dump(mode="json")
    for key in ("gender", "currency", "joined_at", "onboarded"):
        del stored[key]
    loaded = Profile.model_validate(stored)
    assert loaded.sizes == _full().sizes
    assert loaded.joined_at is None
    assert loaded.onboarded is None
    assert loaded.gender is None
    assert loaded.currency is None


def test_the_summary_names_gender_and_currency():
    p = (
        Profile()
        .set(GenderFact(value="non-binary", confirmed_at=THEN), THEN)
        .set(CurrencyFact(code="EUR", confirmed_at=THEN), THEN)
    )
    assert p.summary() == "non-binary, prices in EUR"


def test_a_legacy_profile_json_loads_and_classifies_sizes():
    legacy = {
        "sizes": [
            {"garment_class": "top", "value": "M", "confirmed_at": THEN.isoformat()},
            {
                "garment_class": "pants",
                "value": "30/32",
                "confirmed_at": THEN.isoformat(),
            },
        ],
        "country": {"code": "GB", "confirmed_at": THEN.isoformat()},
    }
    p = Profile.model_validate(legacy)
    assert [(s.value, s.notation) for s in p.sizes] == [
        ("M", "letter"),
        ("30/32", "waist_length"),
    ]
    assert p.gender is None and p.currency is None


def test_a_second_notation_is_added_not_replaced():
    p = Profile().set(_size("top", "M"), NOW).set(_size("top", "18"), NOW)
    assert [(s.value, s.notation) for s in p.sizes] == [
        ("M", "letter"),
        ("18", "number"),
    ]
    assert [s.value for s in p.sizes_for("top")] == ["M", "18"]
    assert p.size_for("top").value == "M"


def test_the_same_notation_is_replaced():
    p = Profile().set(_size("top", "M"), THEN).set(_size("top", "L"), NOW)
    assert [(s.value, s.confirmed_at) for s in p.sizes] == [("L", NOW)]


def test_forget_size_drops_every_notation():
    p = Profile().set(_size("top", "M"), NOW).set(_size("top", "18"), NOW)
    assert p.forget_size("top").sizes == ()


def test_two_facts_of_one_class_and_notation_are_refused():
    with pytest.raises(ValidationError):
        Profile(sizes=(_size("top", "M"), _size("top", "L")))


@pytest.mark.parametrize(
    ("value", "notation"),
    [
        ("M", "letter"),
        ("XXL", "letter"),
        ("3XL", "letter"),
        ("30x30", "waist_length"),
        ("32/32", "waist_length"),
        ("18", "number"),
        ("EU 43", "number"),
    ],
)
def test_classify_size(value, notation):
    assert classify_size(value) == notation


# --- personal style


def test_a_profile_with_a_personal_style_is_not_empty():
    assert not Profile().set(_style(), THEN).is_empty


def test_set_stamps_confirmed_at_and_replaces_the_previous_result():
    first = Profile().set(_style(THEN), THEN)
    assert first.personal_style.confirmed_at == THEN
    newer = _style(THEN).model_copy(update={"version": 2})
    second = first.set(newer, NOW)
    assert second.personal_style.confirmed_at == NOW
    assert second.personal_style.version == 2


def test_forget_clears_personal_style_and_leaves_other_facts():
    full = _full()
    p = full.forget("personal_style")
    assert p.personal_style is None
    assert p.colour == full.colour
    assert p.sizes == full.sizes


def test_personal_style_never_goes_stale():
    p = Profile().set(_style(), THEN)
    assert STALENESS["personal_style"] is None
    assert p.stale(NOW + timedelta(days=3650)) == ()


def test_a_profile_json_without_personal_style_still_loads():
    assert Profile.model_validate({}).personal_style is None
    only_gender = {"gender": {"value": "female", "confirmed_at": THEN.isoformat()}}
    assert Profile.model_validate(only_gender).personal_style is None


def test_the_profile_round_trips_through_json_with_a_personal_style():
    p = _full()
    assert Profile.model_validate(p.model_dump(mode="json")) == p


def test_legacy_profile_without_fragrance_round_trips_and_new_fact_is_nonempty():
    assert Profile.model_validate({"sizes": []}).fragrance is None
    profile = Profile().set(_fragrance(), THEN)
    assert not profile.is_empty
    assert not profile.stale(NOW)
    assert Profile.model_validate_json(profile.model_dump_json()) == profile


def test_the_profile_ignores_unknown_top_level_keys_but_nested_models_do_not():
    profile = Profile.model_validate(
        {
            "country": {"code": "CA", "confirmed_at": NOW.isoformat()},
            "a_key_from_another_version": {"x": 1},
        }
    )
    assert profile.country is not None and profile.country.code == "CA"
    assert "a_key_from_another_version" not in profile.model_dump()
    with pytest.raises(ValidationError):
        Profile.model_validate(
            {"country": {"code": "CA", "confirmed_at": NOW.isoformat(), "extra": 1}}
        )


# --- stated scents


def _note(text, scent_class=None, guessed=False):
    return ScentNote(note=text, scent_class=scent_class, guessed=guessed)


def test_a_scent_note_is_normalised_and_bounded():
    assert _note("  Vétiver   ROOT ").note == "vetiver root"
    for bad in ("", "   ", "x" * 61):
        with pytest.raises(ValidationError):
            _note(bad)
    assert _note("x" * 60).note == "x" * 60


def test_a_scent_class_is_one_of_the_quiz_classes_and_a_guess_needs_one():
    assert _note("oud", "woods", guessed=True).guessed is True
    with pytest.raises(ValidationError):
        _note("oud", "perfumey")
    with pytest.raises(ValidationError):
        _note("oud", None, guessed=True)
    with pytest.raises(ValidationError):
        ScentNote(note="oud", surprise=1)


def test_scent_lists_refuse_repeats_overlap_and_more_than_eight():
    ok = ScentsFact(liked=(_note("rose"),), avoided=(_note("oud"),), confirmed_at=THEN)
    assert ok.liked[0].note == "rose"
    with pytest.raises(ValidationError):
        ScentsFact(liked=(_note("rose"), _note("Rose")), confirmed_at=THEN)
    with pytest.raises(ValidationError):
        ScentsFact(avoided=(_note("oud"), _note("oud", "woods")), confirmed_at=THEN)
    with pytest.raises(ValidationError):
        ScentsFact(liked=(_note("oud"),), avoided=(_note("OUD"),), confirmed_at=THEN)
    eight = tuple(_note(f"note {i}") for i in range(8))
    assert len(ScentsFact(liked=eight, confirmed_at=THEN).liked) == 8
    with pytest.raises(ValidationError):
        ScentsFact(liked=(*eight, _note("one more")), confirmed_at=THEN)
    with pytest.raises(ValidationError):
        ScentsFact(avoided=(*eight, _note("one more")), confirmed_at=THEN)


def test_scents_are_a_kind_that_never_goes_stale_and_counts_as_data():
    assert "scents" in FACT_KINDS
    profile = Profile().set(_scents(), THEN)
    assert not profile.is_empty
    assert not profile.stale(NOW)
    assert profile.forget("scents") == Profile()
    assert Profile.model_validate_json(profile.model_dump_json()) == profile


def test_a_stored_profile_loads_with_or_without_scents():
    assert Profile.model_validate({"sizes": []}).scents is None
    stored = {
        "scents": {
            "liked": [{"note": "rose"}],
            "avoided": [],
            "confirmed_at": THEN.isoformat(),
        }
    }
    assert Profile.model_validate(stored).scents.liked == (_note("rose"),)


def test_with_scents_adds_and_the_latest_statement_wins():
    p = Profile().with_scents(liked_add=(_note("rose"), _note("oud")), now=THEN)
    assert [n.note for n in p.scents.liked] == ["rose", "oud"]
    assert p.scents.confirmed_at == THEN
    p = p.with_scents(avoided_add=(_note("OUD"),), now=NOW)
    assert [n.note for n in p.scents.liked] == ["rose"]
    assert [n.note for n in p.scents.avoided] == ["oud"]
    p = p.with_scents(liked_add=(_note("oud"),), now=NOW)
    assert [n.note for n in p.scents.liked] == ["rose", "oud"]
    assert p.scents.avoided == ()


def test_with_scents_refuses_one_note_added_to_both_lists():
    with pytest.raises(ValueError):
        Profile().with_scents(
            liked_add=(_note("oud"),), avoided_add=(_note("oud"),), now=THEN
        )


def test_with_scents_removes_and_drops_an_emptied_fact():
    p = Profile().with_scents(
        liked_add=(_note("rose"),), avoided_add=(_note("oud"),), now=THEN
    )
    p = p.with_scents(remove=("ROSE",), now=NOW)
    assert p.scents.liked == () and [n.note for n in p.scents.avoided] == ["oud"]
    assert p.with_scents(remove=("oud",), now=NOW).scents is None


def test_with_scents_caps_each_list_by_dropping_the_oldest():
    p = Profile().with_scents(
        liked_add=tuple(_note(f"n{i}") for i in range(8)), now=THEN
    )
    p = p.with_scents(liked_add=(_note("n8"), _note("n9")), now=NOW)
    assert [n.note for n in p.scents.liked] == [f"n{i}" for i in range(2, 10)]


def test_with_scents_returns_the_same_profile_when_nothing_changes():
    p = Profile().with_scents(liked_add=(_note("rose", "floral"),), now=THEN)
    assert p.with_scents(liked_add=(_note("rose", "floral"),), now=NOW) is p
    assert p.with_scents(remove=("never held",), now=NOW) is p
    empty = Profile()
    assert empty.with_scents(now=NOW) is empty
    assert empty.with_scents(remove=("rose",), now=NOW) is empty


def test_with_scents_updates_the_class_of_a_note_already_held():
    p = Profile().with_scents(liked_add=(_note("oud"),), now=THEN)
    p = p.with_scents(liked_add=(_note("oud", "woods", guessed=True),), now=NOW)
    assert p.scents.liked == (_note("oud", "woods", guessed=True),)


def test_with_scents_raises_while_the_quiz_fact_is_saved():
    with pytest.raises(ValueError):
        Profile().set(_fragrance(), THEN).with_scents(
            liked_add=(_note("rose"),), now=NOW
        )


def test_restating_a_held_note_refreshes_its_recency():
    p = Profile().with_scents(
        liked_add=tuple(_note(f"n{i}") for i in range(8)), now=THEN
    )
    p = p.with_scents(liked_add=(_note("n0"),), now=NOW)
    assert [n.note for n in p.scents.liked][-1] == "n0"
    p = p.with_scents(liked_add=(_note("n8"),), now=NOW)
    names = [n.note for n in p.scents.liked]
    assert "n0" in names and "n1" not in names


def test_restating_a_note_with_a_new_class_updates_it_and_moves_it_last():
    p = Profile().with_scents(liked_add=(_note("oud"), _note("rose")), now=THEN)
    p = p.with_scents(liked_add=(_note("oud", "woods", guessed=True),), now=NOW)
    assert p.scents.liked == (_note("rose"), _note("oud", "woods", guessed=True))


def test_the_scent_classes_are_the_quizs_eleven():
    from coolhunter_api.domain.fragrance_quiz import SCENT_CLASSES

    assert len(SCENT_CLASSES) == 11
    assert set(SCENT_CLASSES) == {
        "citrus",
        "green",
        "water",
        "floral",
        "fruit",
        "woods",
        "moss",
        "sweet",
        "spice",
        "smoke",
        "musk",
    }
