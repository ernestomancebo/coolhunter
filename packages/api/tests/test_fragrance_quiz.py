import pytest
from coolhunter_api.domain.fragrance import FragranceProfile
from coolhunter_api.domain.fragrance_quiz import (
    FRAGRANCE_QUIZ,
    Favorite,
    FragranceAnswers,
    derive_affinities,
    scent_class_for,
    validate_answers,
)
from coolhunter_api.platform.errors import InvalidFragranceQuiz
from pydantic import ValidationError


def answers(**changes):
    return FragranceAnswers(
        **(
            {
                "version": 1,
                "favourites": (),
                "notes": ("citrus",),
                "moods": ("unsure",),
                "impressions": ("unsure",),
                "occasions": ("unsure",),
                "projection": "unsure",
                "avoids": (),
            }
            | changes
        )
    )


def test_definition_has_seven_questions_and_selection_limits():
    assert [(q.id, q.min_choices, q.max_choices) for q in FRAGRANCE_QUIZ.questions] == [
        ("favourites", 0, 3),
        ("notes", 1, 3),
        ("moods", 1, 3),
        ("impressions", 1, 3),
        ("occasions", 1, 3),
        ("projection", 1, 1),
        ("avoids", 0, 3),
    ]


@pytest.mark.parametrize(
    "changes",
    [
        {"version": 2},
        {"notes": ()},
        {"notes": ("unsure", "citrus")},
        {"notes": ("citrus", "green", "water", "fruit")},
        {"notes": ("citrus", "citrus")},
        {"moods": ("unknown",)},
        {"avoids": ("citrus",)},
        {"avoids": ("no-fragrance", "smoke")},
        {"projection": "strong"},
        {
            "favourites": (
                Favorite(provider_id="id", label="A"),
                Favorite(provider_id="id", label="B"),
            )
        },
    ],
)
def test_invalid_answers_are_refused(changes):
    with pytest.raises((InvalidFragranceQuiz, ValidationError)):
        validate_answers(answers(**changes))


def test_empty_optional_answers_allowed():
    assert validate_answers(answers()).favourites == ()


def test_equal_likes_split_family_affinity_evenly():
    result = derive_affinities(answers(notes=("citrus", "woods")), ())
    assert [(a.family, a.percent) for a in result.affinities] == [
        ("fresh", 50),
        ("woody", 50),
        ("floral", 0),
        ("amber", 0),
    ]
    assert result.title == "Fresh · Woody"


def test_unresolved_favourite_does_not_impute_family():
    result = derive_affinities(
        answers(
            notes=("unsure",),
            favourites=(Favorite(provider_id=None, label="Unknown perfume"),),
        ),
        (),
    )
    assert result.title == "Still exploring"
    assert all(a.percent == 0 for a in result.affinities)


def test_fragrance_free_overrides_affinity():
    result = derive_affinities(answers(avoids=("no-fragrance",)), ())
    assert result.title == "Fragrance-free"
    assert all(a.percent == 0 for a in result.affinities)


def test_verified_favourite_contributes_40_weight():
    result = derive_affinities(
        answers(favourites=(Favorite(provider_id="scent-a", label="A"),)),
        (FragranceProfile(id="scent-a", house="House", name="A", accords=("woody",)),),
    )
    assert result.affinities[0].family == "woody"
    assert result.affinities[0].percent == 57.14


@pytest.mark.parametrize("version", ["1", True, 1.0])
def test_answers_version_must_be_a_strict_integer(version):
    with pytest.raises(ValidationError):
        FragranceAnswers.model_validate(
            {
                "version": version,
                "favourites": [],
                "notes": ["unsure"],
                "moods": ["unsure"],
                "impressions": ["unsure"],
                "occasions": ["unsure"],
                "projection": "unsure",
            }
        )


def test_avoided_inferred_scents_contribute_no_positive_affinity():
    result = derive_affinities(
        answers(
            notes=("unsure",), moods=("fresh",), avoids=("citrus", "water", "green")
        ),
        (),
    )
    assert result.title == "Still exploring"
    assert all(a.percent == 0 for a in result.affinities)


def test_avoidance_overrides_a_favourite_accord():
    result = derive_affinities(
        answers(
            notes=("unsure",),
            favourites=(Favorite(provider_id="scent-a", label="A"),),
            avoids=("citrus",),
        ),
        (
            FragranceProfile(
                id="scent-a", house="House", name="A", accords=("citrus", "woody")
            ),
        ),
    )
    assert result.title == "Woody"
    assert result.affinities[0].percent == 100


@pytest.mark.parametrize(
    ("note", "expected"),
    [
        ("bergamot", "citrus"),
        ("Jasmine", "floral"),
        ("  Sea   Salt ", "water"),
        ("Vétiver", "moss"),
        ("oud", "woods"),
        ("ambroxan", None),
        ("", None),
    ],
)
def test_scent_class_for_looks_a_note_up_exactly(note, expected):
    assert scent_class_for(note) == expected
