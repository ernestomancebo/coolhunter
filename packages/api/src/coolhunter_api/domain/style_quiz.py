"""The personal style quiz: its fixed definition and its deterministic scoring.

Each required question gives 25% of the score, split equally between the archetypes
the shopper picked. Scores are exact fractions; they are rounded only for display.
"""

from __future__ import annotations

from collections.abc import Sequence
from fractions import Fraction
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict

from coolhunter_api.platform.errors import InvalidStyleQuiz

_MODEL = ConfigDict(frozen=True, extra="forbid")

Archetype = Literal[
    "sporty", "classic", "elegant", "romantic", "creative", "dramatic", "magnetic"
]
ARCHETYPES: tuple[Archetype, ...] = get_args(Archetype)
QUIZ_VERSION = 1
_MAX_CHOICES = 3
_QUESTION_SHARE = Fraction(25)


class Option(BaseModel):
    model_config = _MODEL
    id: str
    label: str
    archetype: Archetype | None


class Question(BaseModel):
    model_config = _MODEL
    id: str
    prompt: str
    required: bool
    min_choices: int
    max_choices: int
    options: tuple[Option, ...]


class QuizDefinition(BaseModel):
    model_config = _MODEL
    version: int
    questions: tuple[Question, ...]


class Answer(BaseModel):
    model_config = _MODEL
    question_id: str
    option_ids: tuple[str, ...]


class Affinity(BaseModel):
    model_config = _MODEL
    archetype: Archetype
    percent: float


class StyleResult(BaseModel):
    model_config = _MODEL
    affinities: tuple[Affinity, ...]
    primary: tuple[Archetype, ...]
    secondary: tuple[Archetype, ...]
    liked: tuple[str, ...]
    avoided: tuple[str, ...]


# Spec table: (appearance, silhouette, details) per archetype, in ARCHETYPES order.
_WORDS: dict[Archetype, tuple[str, str, str]] = {
    "sporty": ("Relaxed", "Loose and comfortable", "Functional"),
    "classic": ("Timeless", "Tailored", "Traditional patterns"),
    "elegant": ("Sophisticated", "Refined and clean", "Understated finishes"),
    "romantic": ("Soft", "Flowing", "Lace and florals"),
    "creative": ("Original", "Unconventional", "Eclectic patterns"),
    "dramatic": ("Striking", "Sculptural", "Studs and metallic hardware"),
    "magnetic": ("Glamorous", "Fitted", "Sheer fabrics and satin"),
}


def _per_archetype(qid: str, prompt: str) -> Question:
    index = {"appearance": 0, "outfit": 0, "silhouette": 1, "details": 2}[qid]
    options = tuple(
        Option(
            id=f"{qid}.{a}",
            label=(f"{_WORDS[a][0]} outfit" if qid == "outfit" else _WORDS[a][index]),
            archetype=a,
        )
        for a in ARCHETYPES
    )
    return Question(
        id=qid,
        prompt=prompt,
        required=True,
        min_choices=1,
        max_choices=_MAX_CHOICES,
        options=options,
    )


def _plain(qid: str, prompt: str, items: Sequence[tuple[str, str]]) -> Question:
    return Question(
        id=qid,
        prompt=prompt,
        required=False,
        min_choices=0,
        max_choices=_MAX_CHOICES,
        options=tuple(
            Option(id=f"{qid}.{slug}", label=label, archetype=None)
            for slug, label in items
        ),
    )


def _build() -> QuizDefinition:
    appearance = _per_archetype("appearance", "How do you want to look?")
    outfit = _per_archetype("outfit", "Which outfits do you love?")
    silhouette = _per_archetype("silhouette", "Which silhouettes suit you?")
    details = _per_archetype("details", "Which details catch your eye?")
    colours = _plain(
        "colours",
        "Which colours do you love?",
        [
            ("black-and-dark", "Black and dark tones"),
            ("neutral", "Neutral"),
            ("earthy", "Earthy"),
            ("pastel", "Pastel"),
            ("vibrant", "Vibrant"),
            ("jewel", "Jewel tones"),
        ],
    )
    materials = _plain(
        "materials",
        "Which materials do you love?",
        [
            ("leather", "Leather"),
            ("denim", "Denim"),
            ("cotton", "Cotton"),
            ("linen", "Linen"),
            ("wool", "Wool"),
            ("cashmere", "Cashmere"),
            ("silk-satin", "Silk and satin"),
            ("velvet", "Velvet"),
            ("lace", "Lace"),
            ("technical", "Technical fabrics"),
        ],
    )
    aesthetics = _plain(
        "aesthetics",
        "Which aesthetics speak to you?",
        [
            ("minimalist", "Minimalist"),
            ("streetwear", "Streetwear"),
            ("gothic", "Gothic"),
            ("punk-rock", "Punk and rock"),
            ("bohemian", "Bohemian"),
            ("preppy", "Preppy"),
            ("vintage", "Vintage"),
            ("quiet-luxury", "Quiet luxury"),
            ("athleisure", "Athleisure"),
            ("avant-garde", "Avant-garde"),
        ],
    )
    avoid = Question(
        id="avoid",
        prompt="What do you want to avoid?",
        required=False,
        min_choices=0,
        max_choices=_MAX_CHOICES,
        options=(
            *colours.options,
            *materials.options,
            *silhouette.options,
            *aesthetics.options,
        ),
    )
    return QuizDefinition(
        version=QUIZ_VERSION,
        questions=(
            appearance,
            outfit,
            silhouette,
            details,
            colours,
            materials,
            aesthetics,
            avoid,
        ),
    )


QUIZ = _build()
_QUESTIONS = {q.id: q for q in QUIZ.questions}
_LIKED_QUESTIONS = ("silhouette", "colours", "materials", "aesthetics")


def _check(answers: tuple[Answer, ...]) -> dict[str, tuple[str, ...]]:
    """Validate the answers against the quiz and return the picks by question."""
    picks: dict[str, tuple[str, ...]] = {}
    for answer in answers:
        question = _QUESTIONS.get(answer.question_id)
        if question is None:
            raise InvalidStyleQuiz(f"Unknown question {answer.question_id!r}.")
        if answer.question_id in picks:
            raise InvalidStyleQuiz(f"Question {answer.question_id!r} answered twice.")
        valid = {o.id for o in question.options}
        ids = answer.option_ids
        if len(set(ids)) != len(ids):
            raise InvalidStyleQuiz(f"Duplicate option in {question.id!r}.")
        for option_id in ids:
            if option_id not in valid:
                raise InvalidStyleQuiz(
                    f"Option {option_id!r} is not an option of {question.id!r}."
                )
        if not question.min_choices <= len(ids) <= question.max_choices:
            raise InvalidStyleQuiz(
                f"Question {question.id!r} takes {question.min_choices} to "
                f"{question.max_choices} choices."
            )
        picks[question.id] = ids
    for question in QUIZ.questions:
        if question.required and question.id not in picks:
            raise InvalidStyleQuiz(f"Question {question.id!r} is required.")
    return picks


def _in_order(question_id: str, ids: tuple[str, ...]) -> tuple[str, ...]:
    chosen = set(ids)
    return tuple(o.id for o in _QUESTIONS[question_id].options if o.id in chosen)


def score_answers(answers: tuple[Answer, ...]) -> StyleResult:
    """Score validated answers; raise InvalidStyleQuiz when they do not fit the quiz."""
    picks = _check(answers)
    scores = {a: Fraction(0) for a in ARCHETYPES}
    for question in QUIZ.questions:
        if not question.required:
            continue
        chosen = picks[question.id]
        by_id = {o.id: o for o in question.options}
        share = _QUESTION_SHARE / len(chosen)
        for option_id in chosen:
            archetype = by_id[option_id].archetype
            assert archetype is not None
            scores[archetype] += share

    liked = tuple(
        i
        for q in ("colours", "materials", "aesthetics")
        for i in _in_order(q, picks.get(q, ()))
    )
    avoided = _in_order("avoid", picks.get("avoid", ()))
    pool = {i for q in _LIKED_QUESTIONS for i in picks.get(q, ())}
    clash = pool.intersection(avoided)
    if clash:
        raise InvalidStyleQuiz(f"Both liked and avoided: {sorted(clash)}.")

    ranked = sorted(ARCHETYPES, key=lambda a: (-scores[a], ARCHETYPES.index(a)))
    distinct = sorted({s for s in scores.values() if s > 0}, reverse=True)
    top = distinct[0]
    nxt = distinct[1] if len(distinct) > 1 else None
    return StyleResult(
        affinities=tuple(
            Affinity(archetype=a, percent=float(round(scores[a], 2))) for a in ranked
        ),
        primary=tuple(a for a in ranked if scores[a] == top),
        secondary=tuple(a for a in ranked if nxt is not None and scores[a] == nxt),
        liked=liked,
        avoided=avoided,
    )
