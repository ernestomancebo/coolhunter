"""Directly stated clothing preferences: the pure change, and the Profile around it."""

import asyncio
from datetime import timedelta

import pytest
from coolhunter_api.domain.clothing_preferences import (
    ClothingChoice,
    ClothingKey,
    ClothingPreferenceChange,
    ClothingPreferences,
    apply_clothing_change,
)
from coolhunter_api.domain.fragrance_quiz import FragranceAnswers, derive_affinities
from coolhunter_api.domain.profile import (
    FragranceFact,
    PersonalStyleFact,
    Profile,
    SizeFact,
)
from coolhunter_api.domain.style_quiz import Affinity, Answer, StyleResult
from coolhunter_api.testing import NOW, USER, InMemoryProfileStore
from pydantic import ValidationError

LATER = NOW + timedelta(hours=1)


def _choice(category="colour", value="black", polarity="like"):
    return ClothingChoice(category=category, value=value, polarity=polarity)


def _upsert(*choices):
    return ClothingPreferenceChange(upsert=choices)


def _style():
    return PersonalStyleFact(
        version=1,
        answers=(Answer(question_id="silhouette", option_ids=("a", "b")),),
        result=StyleResult(
            affinities=(Affinity(archetype="classic", percent=100.0),),
            primary=("classic",),
            secondary=(),
            liked=("navy",),
            avoided=(),
        ),
        confirmed_at=NOW,
    )


def _fragrance():
    answers = FragranceAnswers(
        version=1,
        notes=("citrus",),
        moods=("unsure",),
        impressions=("unsure",),
        occasions=("unsure",),
        projection="unsure",
    )
    return FragranceFact(
        version=1, confirmed_at=NOW, preferences=derive_affinities(answers, ())
    )


def test_direct_preferences_roundtrip_and_replace_polarity():
    profile = Profile()
    assert not profile.clothing_preferences.choices
    liked = apply_clothing_change(
        profile.clothing_preferences, _upsert(_choice(value="Black")), NOW
    )
    avoided = apply_clothing_change(
        liked, _upsert(_choice(value=" black ", polarity="avoid")), NOW
    )
    assert [(c.value, c.polarity) for c in avoided.choices] == [("black", "avoid")]
    assert (
        Profile.model_validate(
            Profile(clothing_preferences=avoided).model_dump()
        ).clothing_preferences
        == avoided
    )


def test_clear_preserves_quiz_and_other_facts():
    original = Profile(
        sizes=(SizeFact(garment_class="outer", value="M", confirmed_at=NOW),),
        personal_style=_style(),
        fragrance=_fragrance(),
        clothing_preferences=apply_clothing_change(
            ClothingPreferences(),
            _upsert(_choice(), _choice("material", "leather")),
            NOW,
        ),
    )
    cleared = original.model_copy(
        update={
            "clothing_preferences": apply_clothing_change(
                original.clothing_preferences, ClothingPreferenceChange(clear=True), NOW
            )
        }
    )
    assert not cleared.clothing_preferences.choices
    assert cleared.personal_style == original.personal_style
    assert cleared.fragrance == original.fragrance
    assert cleared.sizes == original.sizes


def test_unrelated_choices_keep_their_confirmation_stamp_and_remove_by_key():
    first = apply_clothing_change(
        ClothingPreferences(), _upsert(_choice(), _choice("material", "wool")), NOW
    )
    second = apply_clothing_change(
        first,
        ClothingPreferenceChange(
            upsert=(_choice("brand", "Acme"),),
            remove=(ClothingKey(category="material", value=" WOOL "),),
        ),
        LATER,
    )
    stamps = {c.value: c.confirmed_at for c in second.choices}
    assert stamps == {"black": NOW, "Acme": LATER}


def test_the_department_is_stamped_and_cleared_on_request():
    held = apply_clothing_change(
        ClothingPreferences(), ClothingPreferenceChange(set_department="womens"), NOW
    )
    assert (held.department, held.department_confirmed_at) == ("womens", NOW)
    cleared = apply_clothing_change(
        held, ClothingPreferenceChange(clear_department=True), LATER
    )
    assert cleared == ClothingPreferences()


def test_replaying_duplicate_normalized_values_yields_one_fact():
    prefs = apply_clothing_change(
        ClothingPreferences(),
        _upsert(
            _choice(value="Black"), _choice(value="  black"), _choice(value="BLACK")
        ),
        NOW,
    )
    again = apply_clothing_change(prefs, _upsert(_choice(value="black")), NOW)
    assert len(prefs.choices) == 1 and again == prefs


@pytest.mark.parametrize(
    "build",
    [
        lambda: ClothingChoice(category="colour", value="x", polarity="love"),
        lambda: ClothingChoice(category="shoe", value="x", polarity="like"),
        lambda: ClothingChoice(category="colour", value="  ", polarity="like"),
        lambda: ClothingChoice(category="colour", value="", polarity="like"),
        lambda: ClothingChoice(category="colour", value="x" * 121, polarity="like"),
        lambda: ClothingPreferenceChange(set_department="kids"),
        lambda: ClothingPreferenceChange(set_department="mens", clear_department=True),
        lambda: ClothingPreferenceChange(clear=True, upsert=(_choice(),)),
        lambda: _upsert(_choice(), _choice(polarity="avoid")),
        lambda: ClothingPreferenceChange(
            upsert=(_choice(),), remove=(ClothingKey(category="colour", value="Black"),)
        ),
    ],
)
def test_invalid_input_and_contradictory_changes_are_rejected(build):
    with pytest.raises(ValidationError):
        build()


def test_a_value_of_exactly_120_characters_is_accepted():
    assert _choice(value="x" * 120).value == "x" * 120


def test_a_legacy_profile_without_the_field_loads_and_an_empty_value_is_empty():
    legacy = Profile().model_dump()
    del legacy["clothing_preferences"]
    loaded = Profile.model_validate(legacy)
    assert loaded.clothing_preferences == ClothingPreferences()
    assert loaded.is_empty
    held = Profile(
        clothing_preferences=apply_clothing_change(
            ClothingPreferences(), _upsert(_choice()), NOW
        )
    )
    assert not held.is_empty


def test_a_profile_with_an_unknown_top_level_key_still_loads():
    document = {**Profile().model_dump(), "from_the_future": {"a": 1}}
    assert Profile.model_validate(document) == Profile()
    nested = Profile().model_dump()
    nested["clothing_preferences"]["surprise"] = 1
    with pytest.raises(ValidationError):
        Profile.model_validate(nested)


def test_mutate_concurrent_disjoint_facts_in_memory():
    async def scenario():
        profiles = InMemoryProfileStore()

        await asyncio.gather(
            profiles.mutate(
                USER,
                lambda p: p.set(
                    SizeFact(garment_class="outer", value="M", confirmed_at=NOW), NOW
                ),
            ),
            profiles.mutate(
                USER,
                lambda p: p.model_copy(
                    update={
                        "clothing_preferences": apply_clothing_change(
                            p.clothing_preferences, _upsert(_choice()), NOW
                        )
                    }
                ),
            ),
        )
        return await profiles.load(USER)

    profile = asyncio.run(scenario())
    assert [s.value for s in profile.sizes] == ["M"]
    assert [c.value for c in profile.clothing_preferences.choices] == ["black"]


@pytest.mark.parametrize(
    ("category", "stated", "canonical"),
    [
        ("material", "Silk and satin", "silk-satin"),
        ("material", " silk-satin ", "silk-satin"),
        ("colour", "Jewel tones", "jewel"),
        ("colour", "Black and dark tones", "black-and-dark"),
        ("aesthetic", "Quiet  Luxury", "quiet-luxury"),
        ("silhouette", "Tailored", "classic"),
        ("colour", "Navy", "navy"),
        ("material", "Leather", "leather"),
        ("brand", "Quiet Luxury", "Quiet Luxury"),
    ],
)
def test_known_quiz_vocabulary_resolves_to_one_canonical_form(
    category, stated, canonical
):
    assert _choice(category, stated).value == canonical


def test_a_label_and_its_slug_are_the_same_fact_and_match_the_quiz_ids():
    prefs = apply_clothing_change(
        ClothingPreferences(),
        _upsert(_choice("material", "Silk and satin")),
        NOW,
    )
    again = apply_clothing_change(
        prefs, _upsert(_choice("material", "silk-satin", "avoid")), LATER
    )
    assert [(c.value, c.polarity) for c in again.choices] == [("silk-satin", "avoid")]
    assert f"materials.{again.choices[0].value}" in _quiz_ids()
    removed = apply_clothing_change(
        again,
        ClothingPreferenceChange(
            remove=(ClothingKey(category="material", value="Silk and Satin"),)
        ),
        LATER,
    )
    assert not removed.choices


def _quiz_ids():
    from coolhunter_api.domain.style_quiz import QUIZ

    return {o.id for q in QUIZ.questions for o in q.options}
