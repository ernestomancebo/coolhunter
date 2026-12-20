import json
from fractions import Fraction
from pathlib import Path

import pytest
from coolhunter_api.domain.style_quiz import (
    ARCHETYPES,
    QUIZ,
    Answer,
    score_answers,
)
from coolhunter_api.platform.errors import InvalidStyleQuiz

ORDER = ("sporty", "classic", "elegant", "romantic", "creative", "dramatic", "magnetic")
REQUIRED = ("appearance", "outfit", "silhouette", "details")


def _q(qid):
    return next(q for q in QUIZ.questions if q.id == qid)


def _a(qid, *slugs):
    return Answer(question_id=qid, option_ids=tuple(f"{qid}.{s}" for s in slugs))


def _base(*slugs):
    return tuple(_a(q, *slugs) for q in REQUIRED)


def test_the_quiz_has_eight_questions_in_order():
    assert [q.id for q in QUIZ.questions] == [
        *REQUIRED,
        "colours",
        "materials",
        "aesthetics",
        "avoid",
    ]
    for q in QUIZ.questions[:4]:
        assert (q.required, q.min_choices, q.max_choices) == (True, 1, 3)
    for q in QUIZ.questions[4:]:
        assert (q.required, q.min_choices, q.max_choices) == (False, 0, 3)


def test_each_required_question_has_one_option_per_archetype_in_spec_order():
    assert ARCHETYPES == ORDER
    for qid in REQUIRED:
        opts = _q(qid).options
        assert [o.archetype for o in opts] == list(ORDER)
        assert [o.id for o in opts] == [f"{qid}.{a}" for a in ORDER]


def test_optional_questions_hold_the_specs_options():
    assert len(_q("colours").options) == 6
    assert len(_q("materials").options) == 10
    assert len(_q("aesthetics").options) == 10
    for qid in ("colours", "materials", "aesthetics"):
        assert all(o.archetype is None for o in _q(qid).options)


def test_option_ids_are_unique_and_avoid_only_reuses_existing_ids():
    own = [o.id for q in QUIZ.questions if q.id != "avoid" for o in q.options]
    assert len(own) == len(set(own))
    avoid = [o.id for o in _q("avoid").options]
    assert len(avoid) == len(set(avoid)) == 6 + 10 + 10 + 7
    assert set(avoid) <= set(own)
    assert not any(i.startswith(("appearance.", "outfit.", "details.")) for i in avoid)


def test_a_question_splits_its_25_percent_between_its_selections():
    answers = (_a("appearance", "sporty", "classic"), *_base("elegant")[1:])
    result = score_answers(answers)
    pct = {a.archetype: a.percent for a in result.affinities}
    assert pct["sporty"] == 12.5
    assert pct["classic"] == 12.5
    assert pct["elegant"] == 75.0


def test_one_archetype_in_all_four_questions_scores_100():
    result = score_answers(_base("dramatic"))
    assert result.affinities[0].archetype == "dramatic"
    assert result.affinities[0].percent == 100.0
    assert result.primary == ("dramatic",)
    assert result.secondary == ()


def test_a_tie_is_kept_and_both_are_primary():
    answers = tuple(_a(q, "sporty", "classic") for q in REQUIRED)
    result = score_answers(answers)
    assert result.primary == ("sporty", "classic")
    assert result.affinities[0].percent == result.affinities[1].percent == 50.0


def test_secondary_is_the_next_distinct_nonzero_score_and_ties_stay():
    answers = (
        _a("appearance", "sporty"),
        _a("outfit", "sporty"),
        _a("silhouette", "classic"),
        _a("details", "elegant"),
    )
    result = score_answers(answers)
    assert result.primary == ("sporty",)
    assert result.secondary == ("classic", "elegant")
    answers = (
        _a("appearance", "sporty"),
        _a("outfit", "sporty"),
        _a("silhouette", "sporty"),
        _a("details", "elegant"),
    )
    assert score_answers(answers).secondary == ("elegant",)


def test_all_seven_affinities_are_returned_highest_first_then_spec_order():
    answers = (
        _a("appearance", "magnetic"),
        _a("outfit", "romantic"),
        _a("silhouette", "romantic"),
        _a("details", "classic"),
    )
    result = score_answers(answers)
    assert [a.archetype for a in result.affinities] == [
        "romantic",
        "classic",
        "magnetic",
        "sporty",
        "elegant",
        "creative",
        "dramatic",
    ]
    assert [a.percent for a in result.affinities] == [50.0, 25.0, 25.0, 0, 0, 0, 0]


def test_a_three_way_split_does_not_invent_a_difference():
    answers = (_a("appearance", "sporty", "classic", "elegant"), *_base("magnetic")[1:])
    result = score_answers(answers)
    pct = {a.archetype: a.percent for a in result.affinities}
    third = float(round(Fraction(25, 3), 2))
    assert pct["sporty"] == pct["classic"] == pct["elegant"] == third
    assert all(isinstance(a.percent, float) for a in result.affinities)


def test_scoring_does_not_depend_on_answer_or_option_order():
    answers = (
        _a("appearance", "sporty", "classic"),
        _a("outfit", "creative"),
        _a("silhouette", "creative", "sporty"),
        _a("details", "dramatic"),
        _a("colours", "neutral", "earthy"),
        Answer(
            question_id="avoid", option_ids=("materials.lace", "silhouette.dramatic")
        ),
    )
    flipped = tuple(
        Answer(question_id=a.question_id, option_ids=tuple(reversed(a.option_ids)))
        for a in reversed(answers)
    )
    assert score_answers(answers) == score_answers(flipped)


def test_liked_collects_silhouette_free_optional_picks_and_avoided_the_avoid_picks():
    answers = (
        *_base("sporty"),
        _a("colours", "earthy", "black-and-dark"),
        _a("materials", "wool"),
        _a("aesthetics", "preppy"),
        Answer(
            question_id="avoid",
            option_ids=("aesthetics.punk-rock", "silhouette.dramatic"),
        ),
    )
    result = score_answers(answers)
    assert result.liked == (
        "colours.black-and-dark",
        "colours.earthy",
        "materials.wool",
        "aesthetics.preppy",
    )
    assert result.avoided == ("silhouette.dramatic", "aesthetics.punk-rock")


def _bad(*extra, base=None):
    return (*(base if base is not None else _base("sporty")), *extra)


def test_refusals():
    cases = {
        "unknown question": _bad(Answer(question_id="nope", option_ids=("nope.x",))),
        "unknown option": _bad(
            Answer(question_id="colours", option_ids=("colours.x",))
        ),
        "other question's option": _bad(
            Answer(question_id="colours", option_ids=("materials.wool",))
        ),
        "duplicate option": _bad(
            Answer(question_id="colours", option_ids=("colours.neutral",) * 2)
        ),
        "duplicate question": _bad(_a("colours", "neutral"), _a("colours", "earthy")),
        "required missing": _base("sporty")[1:],
        "required empty": (
            Answer(question_id="appearance", option_ids=()),
            *_base("sporty")[1:],
        ),
        "four selections": (
            _a("appearance", "sporty", "classic", "elegant", "romantic"),
            *_base("sporty")[1:],
        ),
        "optional four": _bad(_a("colours", "neutral", "earthy", "pastel", "vibrant")),
        "avoid four": _bad(
            Answer(
                question_id="avoid",
                option_ids=(
                    "colours.neutral",
                    "colours.earthy",
                    "materials.wool",
                    "materials.lace",
                ),
            )
        ),
        "liked and avoided": _bad(
            _a("colours", "neutral"),
            Answer(question_id="avoid", option_ids=("colours.neutral",)),
        ),
        "silhouette liked and avoided": _bad(
            Answer(question_id="avoid", option_ids=("silhouette.sporty",))
        ),
    }
    for name, answers in cases.items():
        with pytest.raises(InvalidStyleQuiz):
            score_answers(answers)
        assert name


def test_every_quiz_option_has_a_manifest_entry():
    root = Path(__file__).resolve().parents[3]
    manifest = json.loads((root / "apps/web/lib/style-quiz-manifest.json").read_text())
    assert set(manifest) == {o.id for q in QUIZ.questions for o in q.options}
