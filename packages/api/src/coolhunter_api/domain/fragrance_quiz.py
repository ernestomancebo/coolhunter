"""Seven fragrance questions and deterministic family affinities."""

import unicodedata
from collections import Counter
from fractions import Fraction
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints

from coolhunter_api.domain.fragrance import FragranceProfile
from coolhunter_api.platform.errors import InvalidFragranceQuiz

_MODEL = ConfigDict(frozen=True, extra="forbid")
FRAGRANCE_QUIZ_VERSION = 1
Family = Literal["fresh", "floral", "amber", "woody"]
FAMILIES: tuple[Family, ...] = ("fresh", "floral", "amber", "woody")
UNSURE = "unsure"
FRAGRANCE_FREE = "no-fragrance"


class Favorite(BaseModel):
    model_config = _MODEL
    provider_id: (
        Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,120}$")] | None
    ) = None
    label: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
    ]


class FragranceAnswers(BaseModel):
    model_config = _MODEL
    version: StrictInt
    favourites: tuple[Favorite, ...] = Field(default=(), max_length=3)
    notes: tuple[str, ...] = Field(max_length=3)
    moods: tuple[str, ...] = Field(max_length=3)
    impressions: tuple[str, ...] = Field(max_length=3)
    occasions: tuple[str, ...] = Field(max_length=3)
    projection: str
    avoids: tuple[str, ...] = Field(default=(), max_length=3)


class Option(BaseModel):
    model_config = _MODEL
    id: str
    label: str
    description: str = ""


class Question(BaseModel):
    model_config = _MODEL
    id: str
    title: str
    hint: str
    min_choices: int
    max_choices: int
    options: tuple[Option, ...] = ()
    unsure: bool = False


class FragranceQuizDefinition(BaseModel):
    model_config = _MODEL
    version: int
    questions: tuple[Question, ...]


class FamilyAffinity(BaseModel):
    model_config = _MODEL
    family: Family
    percent: float


class FragrancePreferences(BaseModel):
    model_config = _MODEL
    affinities: tuple[FamilyAffinity, ...]
    title: str
    answers: FragranceAnswers


# Quiz tags, labels, family, and the provider terms that express each tag.
_SCENTS: dict[str, tuple[str, str, Family, tuple[str, ...]]] = {
    "citrus": (
        "Citrus",
        "Lemon, grapefruit",
        "fresh",
        ("citrus", "bergamot", "orange", "lemon", "grapefruit", "mandarin"),
    ),
    "green": (
        "Green & herbal",
        "Grass, lavender, basil",
        "fresh",
        ("green", "herbal", "aromatic", "lavender", "grass", "basil", "sage"),
    ),
    "water": (
        "Marine & mineral",
        "Sea air, rain, salt",
        "fresh",
        ("aquatic", "marine", "mineral", "sea salt", "flint", "ozonic"),
    ),
    "floral": (
        "Flowers",
        "Rose, jasmine",
        "floral",
        ("floral", "white floral", "rose", "jasmine", "orange blossom", "iris"),
    ),
    "fruit": (
        "Fruit",
        "Pear, peach, berries",
        "floral",
        (
            "fruit",
            "fruity",
            "pear",
            "peach",
            "apple",
            "cherry",
            "pineapple",
            "fig",
            "berries",
        ),
    ),
    "woods": (
        "Woods",
        "Cedar, sandalwood",
        "woody",
        ("woody", "woods", "cedar", "cedarwood", "sandalwood", "guaiac wood", "oud"),
    ),
    "moss": (
        "Earth & moss",
        "Vetiver, patchouli",
        "woody",
        ("mossy", "earthy", "oakmoss", "vetiver", "patchouli"),
    ),
    "sweet": (
        "Sweet & warm",
        "Vanilla, caramel",
        "amber",
        ("sweet", "amber", "vanilla", "gourmand", "caramel", "tonka bean", "benzoin"),
    ),
    "spice": (
        "Spices",
        "Cardamom, pepper",
        "amber",
        ("spicy", "warm spicy", "fresh spicy", "pepper", "cardamom", "cinnamon"),
    ),
    "smoke": (
        "Smoke & leather",
        "Incense, tobacco",
        "woody",
        ("smoky", "leather", "leathery", "incense", "tobacco", "boozy", "rum"),
    ),
    "musk": (
        "Clean & powdery",
        "Musk, clean linen",
        "floral",
        ("musk", "musky", "powdery", "clean", "ambrette", "aldehydic"),
    ),
}
_MOODS = {
    "fresh": ("Refreshed", ("citrus", "water", "green")),
    "calm": ("Calm", ("woods", "musk", "floral")),
    "comfort": ("Comforted", ("sweet", "woods", "musk")),
    "confident": ("Confident", ("woods", "green", "moss")),
    "sensual": ("Sensual", ("sweet", "spice", "musk", "floral")),
    "curious": ("Curious", ("green", "spice", "fruit", "smoke")),
    "nostalgic": ("Nostalgic", ("sweet", "musk", "woods")),
}
_IMPRESSIONS = {
    "approachable": ("Approachable", ("citrus", "fruit", "musk")),
    "refined": ("Refined", ("woods", "moss", "green", "floral")),
    "understated": ("Understated", ("musk", "woods", "water")),
    "bold": ("Bold", ("smoke", "spice", "sweet")),
    "mysterious": ("Mysterious", ("smoke", "spice", "woods")),
    "glamorous": ("Glamorous", ("floral", "sweet", "musk")),
}
_OCCASIONS = {
    "everyday": ("Everyday", "An easy daily scent"),
    "work": ("Work", "Meetings and office"),
    "evening": ("Evening", "Dinner or a night out"),
    "date": ("Date", "Close encounters"),
    "special": ("Special occasion", "Celebrations"),
    "home": ("At home", "For myself"),
}
_PROJECTIONS = {
    "close": ("Close to skin", "Mostly for me"),
    "moderate": ("Moderate", "People nearby notice"),
    "prominent": ("Prominent", "A noticeable presence"),
}
_NOTE_OPTIONS = tuple(
    Option(id=k, label=v[0], description=v[1]) for k, v in _SCENTS.items()
)


def _question(
    id: str,
    title: str,
    hint: str,
    options: tuple[Option, ...],
    minimum: int = 1,
    maximum: int = 3,
    unsure: bool = True,
) -> Question:
    return Question(
        id=id,
        title=title,
        hint=hint,
        options=options,
        min_choices=minimum,
        max_choices=maximum,
        unsure=unsure,
    )


FRAGRANCE_QUIZ = FragranceQuizDefinition(
    version=FRAGRANCE_QUIZ_VERSION,
    questions=(
        _question(
            "favourites",
            "Which fragrances have you enjoyed?",
            "Optional. Search and select up to 3 fragrances you know and love.",
            (),
            minimum=0,
            unsure=False,
        ),
        _question(
            "notes",
            "Which scents are you drawn to?",
            "Think of smells you enjoy in everyday life. Pick 1 to 3.",
            _NOTE_OPTIONS,
        ),
        _question(
            "moods",
            "How would you like a fragrance to make you feel?",
            "Pick 1 to 3 feelings.",
            tuple(Option(id=k, label=v[0]) for k, v in _MOODS.items()),
        ),
        _question(
            "impressions",
            "How would you like to come across?",
            "Pick 1 to 3 impressions.",
            tuple(Option(id=k, label=v[0]) for k, v in _IMPRESSIONS.items()),
        ),
        _question(
            "occasions",
            "When would you wear your fragrance?",
            "Pick 1 to 3 occasions.",
            tuple(
                Option(id=k, label=v[0], description=v[1])
                for k, v in _OCCASIONS.items()
            ),
        ),
        _question(
            "projection",
            "How noticeable should it be?",
            "Choose the amount of presence you feel comfortable with.",
            tuple(
                Option(id=k, label=v[0], description=v[1])
                for k, v in _PROJECTIONS.items()
            ),
            maximum=1,
        ),
        _question(
            "avoids",
            "Anything you'd rather avoid?",
            "Optional. Choose up to 3 scents or accords you dislike.",
            _NOTE_OPTIONS
            + (Option(id=FRAGRANCE_FREE, label="I prefer fragrance-free"),),
            minimum=0,
            unsure=False,
        ),
    ),
)


def validate_answers(answers: FragranceAnswers) -> FragranceAnswers:
    if answers.version != FRAGRANCE_QUIZ_VERSION:
        raise InvalidFragranceQuiz("Quiz version is no longer supported.")
    keys = tuple(f.provider_id or normalize(f.label) for f in answers.favourites)
    if len(set(keys)) != len(keys):
        raise InvalidFragranceQuiz("Choose each favourite once.")
    for question in FRAGRANCE_QUIZ.questions[1:]:
        value = getattr(answers, question.id)
        picks = (value,) if question.id == "projection" else value
        allowed = {option.id for option in question.options}
        if question.unsure:
            allowed.add(UNSURE)
        if (
            not question.min_choices <= len(picks) <= question.max_choices
            or not set(picks) <= allowed
            or len(set(picks)) != len(picks)
            or (len(picks) > 1 and (UNSURE in picks or FRAGRANCE_FREE in picks))
        ):
            raise InvalidFragranceQuiz(f"Invalid choices for {question.id}.")
    if set(answers.notes) & set(answers.avoids):
        raise InvalidFragranceQuiz("A scent cannot be both liked and avoided.")
    return answers


def normalize(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.casefold())
    return " ".join(
        "".join(c for c in normalized if not unicodedata.combining(c)).split()
    )


# the 11 scent class ids, as the quiz knows them
SCENT_CLASSES: tuple[str, ...] = tuple(_SCENTS)


def scent_class_for(note: str) -> str | None:
    """The quiz class whose term list holds the normalised note exactly; None if none."""
    normalized = normalize(note)
    return next((tag for tag, spec in _SCENTS.items() if normalized in spec[3]), None)


def quiz_note_terms(
    answers: FragranceAnswers, *, avoided: bool = False
) -> tuple[str, ...]:
    """The provider terms of the scent classes chosen (or, with `avoided`, avoided).

    The class term lists are interleaved (each class's first term, then each
    class's second term, ...), so any prefix covers every class chosen. Unsure
    and fragrance-free are not classes and add nothing.
    """
    chosen = answers.avoids if avoided else answers.notes
    lists = [_SCENTS[tag][3] for tag in chosen if tag in _SCENTS]
    terms: list[str] = []
    for index in range(max((len(t) for t in lists), default=0)):
        for term_list in lists:
            if index < len(term_list) and term_list[index] not in terms:
                terms.append(term_list[index])
    return tuple(terms)


def profile_tags(profile: FragranceProfile) -> frozenset[str]:
    terms = list(profile.accords or ()) + list(profile.key_notes or ())
    if profile.pyramid:
        for notes in (profile.pyramid.top, profile.pyramid.heart, profile.pyramid.base):
            terms.extend(notes or ())
    normalized = {normalize(term) for term in terms}
    return frozenset(
        tag for tag, spec in _SCENTS.items() if normalized.intersection(spec[3])
    )


def preference_tags(answers: FragranceAnswers) -> frozenset[str]:
    return frozenset(
        tag
        for selection, mapping in (
            (answers.moods, _MOODS),
            (answers.impressions, _IMPRESSIONS),
        )
        for option in selection
        if option in mapping
        for tag in mapping[option][1]
    )


def ranked_preference_tags(answers: FragranceAnswers) -> tuple[str, ...]:
    """Mood and impression tags, most implied first, ties in vocabulary order."""
    counts: Counter[str] = Counter(
        tag
        for selection, mapping in (
            (answers.moods, _MOODS),
            (answers.impressions, _IMPRESSIONS),
        )
        for option in selection
        if option in mapping
        for tag in mapping[option][1]
    )
    order = {tag: index for index, tag in enumerate(_SCENTS)}
    return tuple(sorted(counts, key=lambda tag: (-counts[tag], order[tag])))


def tag_label(tag: str) -> str:
    return _SCENTS[tag][0]


def derive_affinities(
    answers: FragranceAnswers, favorites: tuple[FragranceProfile, ...]
) -> FragrancePreferences:
    validate_answers(answers)
    values: Counter[Family] = Counter()
    chosen_ids = {f.provider_id for f in answers.favourites}
    avoided = set(answers.avoids)
    if FRAGRANCE_FREE not in answers.avoids:
        evidence = (
            (
                40,
                [
                    tag
                    for profile in favorites
                    if profile.id in chosen_ids
                    for tag in profile_tags(profile)
                ],
            ),
            (30, list(answers.notes)),
            (15, list(preference_tags(answers))),
        )
        for weight, tags in evidence:
            mapped = [
                _SCENTS[tag][2] for tag in tags if tag in _SCENTS and tag not in avoided
            ]
            for family in mapped:
                values[family] += Fraction(weight, len(mapped))
    total = sum(values.values())
    ordered = sorted(FAMILIES, key=lambda family: -values[family])
    affinities = tuple(
        FamilyAffinity(
            family=family,
            percent=round(float(values[family] * 100 / total), 2) if total else 0,
        )
        for family in ordered
    )
    if FRAGRANCE_FREE in answers.avoids:
        title = "Fragrance-free"
    elif total == 0:
        title = "Still exploring"
    else:
        title = " · ".join(a.family.title() for a in affinities[:2] if a.percent >= 20)
    return FragrancePreferences(affinities=affinities, title=title, answers=answers)
