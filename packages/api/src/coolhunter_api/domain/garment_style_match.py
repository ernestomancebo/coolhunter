"""Deterministic, evidence-based style ranking for catalog garments.

Evidence is read from the product title and the selected variant's options only:
the catalog exposes no brand, vendor or material field (see the Task 4 probe), and
the seller is a retailer, never the brand. A structured variant option overrides
the title for its category. Anything absent, ambiguous or negated ("faux
leather", "lace-up") is unknown, and unknown is neutral: it never scores, never
gives a reason and only excludes when the request asks for verified absence.

Weights (vocabulary version 1): a direct like/avoid is +8/-8 per evidenced
characteristic; a quiz like/avoid is +4/-4 when no direct decision names that
characteristic; the archetype contribution is 3 x the summed affinity shares of
the evidenced archetypes, capped at 3. Each normalized characteristic counts once.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal

from pydantic import BaseModel, ConfigDict

from coolhunter_api.domain.catalog import CatalogProduct, CatalogVariant, GarmentRequest
from coolhunter_api.domain.clothing_preferences import (
    ClothingCategory,
    ClothingPolarity,
    normalize_value,
)
from coolhunter_api.domain.colour import srgb_to_lab
from coolhunter_api.domain.palette_colours import SHADES
from coolhunter_api.domain.palette_match import resolve_shade
from coolhunter_api.domain.profile import Season
from coolhunter_api.domain.style_quiz import ARCHETYPES, QUIZ, Affinity, Archetype

VOCABULARY_VERSION = 1

PreferencePolarity = ClothingPolarity

_MODEL = ConfigDict(frozen=True, extra="forbid")
_WORD = re.compile(r"[a-z0-9]+")

DIRECT_WEIGHT = 8.0
QUIZ_WEIGHT = 4.0
ARCHETYPE_CAP = 3.0
PALETTE_REASON = "Palette-compatible shade"


def _words(text: str) -> tuple[str, ...]:
    return tuple(_WORD.findall(text.casefold()))


def _phrases(*aliases: str) -> tuple[tuple[str, ...], ...]:
    return tuple(_words(alias) for alias in aliases)


# --- the versioned vocabulary -------------------------------------------------

# quiz material slug -> phrases that evidence it
_MATERIALS: Mapping[str, tuple[tuple[str, ...], ...]] = MappingProxyType(
    {
        "leather": _phrases(
            "leather", "lambskin", "nappa", "suede", "cowhide", "calfskin"
        ),
        "denim": _phrases("denim", "chambray"),
        "cotton": _phrases("cotton"),
        "linen": _phrases("linen"),
        "wool": _phrases("wool", "merino", "lambswool", "tweed"),
        "cashmere": _phrases("cashmere"),
        "silk-satin": _phrases("silk", "satin", "charmeuse"),
        "velvet": _phrases("velvet"),
        "lace": _phrases("lace"),
        "technical": _phrases(
            "gore tex", "goretex", "softshell", "ripstop", "technical fabric"
        ),
    }
)
# a material word next to these is an imitation or a look, not the material
# ... and next to these it is negated: "no leather", "leather-free"
_NOT_BEFORE = frozenset(
    {
        "faux",
        "vegan",
        "pu",
        "fake",
        "imitation",
        "synthetic",
        "mock",
        "artificial",
        "no",
        "non",
        "not",
        "without",
    }
)
_NOT_AFTER = frozenset(
    {"look", "effect", "like", "style", "print", "finish", "up", "free"}
)

# silhouette slugs are the archetypes the quiz's silhouette options stand for
_SILHOUETTES: Mapping[Archetype, tuple[tuple[str, ...], ...]] = MappingProxyType(
    {
        "sporty": _phrases("relaxed", "oversized", "loose", "baggy", "relaxed fit"),
        "classic": _phrases("tailored", "regular fit"),
        "elegant": _phrases("streamlined", "clean lines"),
        "romantic": _phrases("flowing", "flowy", "floaty", "draped"),
        "creative": _phrases("asymmetric", "asymmetrical", "deconstructed"),
        "dramatic": _phrases("sculptural", "sculpted"),
        "magnetic": _phrases("fitted", "bodycon", "slim fit", "skinny"),
    }
)
# details and appearance words per archetype: the quiz's spec table, observable
_DETAILS: Mapping[Archetype, tuple[tuple[str, ...], ...]] = MappingProxyType(
    {
        "sporty": _phrases("utility", "cargo", "drawstring", "functional"),
        "classic": _phrases(
            "pinstripe",
            "houndstooth",
            "tartan",
            "plaid",
            "herringbone",
            "argyle",
            "timeless",
        ),
        "elegant": _phrases("understated", "sophisticated"),
        # lace counts through the guarded material reading, so lace-up does not
        "romantic": _phrases("floral", "ruffle", "ruffled", "ruffles"),
        "creative": _phrases("patchwork", "eclectic", "unconventional"),
        "dramatic": _phrases("studded", "studs", "metallic", "hardware", "striking"),
        "magnetic": _phrases(
            "sheer", "mesh", "satin", "sequin", "sequined", "glamorous"
        ),
    }
)
_AESTHETICS: Mapping[str, tuple[tuple[str, ...], ...]] = MappingProxyType(
    {
        "minimalist": _phrases("minimalist", "minimal"),
        "streetwear": _phrases("streetwear"),
        "gothic": _phrases("gothic", "goth"),
        "punk-rock": _phrases("punk", "grunge"),
        "bohemian": _phrases("bohemian", "boho"),
        "preppy": _phrases("preppy"),
        "vintage": _phrases("vintage", "retro"),
        "quiet-luxury": _phrases("quiet luxury"),
        "athleisure": _phrases("athleisure"),
        "avant-garde": _phrases("avant garde"),
    }
)
# the word a liked characteristic is searched by
_QUERY_WORD: Mapping[tuple[str, str], str] = MappingProxyType(
    {
        **{("material", slug): phrases[0][0] for slug, phrases in _MATERIALS.items()},
        ("material", "technical"): "technical",
        **{
            ("silhouette", slug): " ".join(phrases[0])
            for slug, phrases in _SILHOUETTES.items()
        },
        **{
            ("aesthetic", slug): " ".join(phrases[0])
            for slug, phrases in _AESTHETICS.items()
        },
    }
)

_OPTION_CATEGORY: Mapping[str, ClothingCategory] = MappingProxyType(
    {
        "color": "colour",
        "colour": "colour",
        "material": "material",
        "fabric": "material",
        "composition": "material",
        "fit": "silhouette",
        "silhouette": "silhouette",
        "cut": "silhouette",
    }
)

# --- colour groups from the shade registry ------------------------------------

_FAMILY_WORDS = frozenset(
    {
        "black",
        "white",
        "gray",
        "grey",
        "beige",
        "brown",
        "red",
        "pink",
        "orange",
        "yellow",
        "green",
        "blue",
        "purple",
        "teal",
    }
)
_FAMILY_GROUPS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "black": frozenset({"black-and-dark", "neutral"}),
        "white": frozenset({"neutral"}),
        "gray": frozenset({"neutral"}),
        "beige": frozenset({"neutral"}),
        "brown": frozenset({"earthy"}),
    }
)
_NEUTRAL_NAMES = ("camel", "khaki", "beige", "tan", "navy", "cream", "ivory", "taupe")
_EARTHY_NAMES = (
    "olive",
    "rust",
    "ochre",
    "mustard",
    "moss",
    "terracotta",
    "sage",
    "khaki",
    "camel",
    "bronze",
)
_JEWEL_NAMES = (
    "emerald",
    "sapphire",
    "ruby",
    "amethyst",
    "plum",
    "aubergine",
    "teal",
    "royal",
    "cobalt",
    "garnet",
    "jade",
)


def _named(name: str, keys: tuple[str, ...]) -> bool:
    return any(key in _words(name) for key in keys)


def _shade_groups(name: str) -> frozenset[str]:
    shade = SHADES[name]
    rgb = tuple(int(shade.hex[i : i + 2], 16) / 255 for i in (1, 3, 5))
    lab = srgb_to_lab(rgb)
    chroma = math.hypot(lab.a, lab.b)
    groups: set[str] = set(_FAMILY_GROUPS.get(shade.family, ()))
    if lab.L < 30:
        groups.add("black-and-dark")
    if chroma < 12 or _named(name, _NEUTRAL_NAMES):
        groups.add("neutral")
    if shade.family == "brown" or _named(name, _EARTHY_NAMES):
        groups.add("earthy")
    if shade.family != "white" and lab.L >= 75 and 10 <= chroma <= 45:
        groups.add("pastel")
    if chroma >= 60 and lab.L >= 35:
        groups.add("vibrant")
    if _named(name, _JEWEL_NAMES):
        groups.add("jewel")
    return frozenset(groups)


_GROUPS = MappingProxyType({name: _shade_groups(name) for name in SHADES})


def _family(word: str) -> str:
    return "gray" if word == "grey" else word


def _colour_values(text: str, *, title: bool) -> frozenset[str]:
    """The shade, its family and its colour groups; empty when unresolved."""
    shade = resolve_shade(text, title=title)
    if shade is not None:
        return frozenset({shade, SHADES[shade].family, *_GROUPS[shade]})
    families = {_family(w) for w in _words(text) if w in _FAMILY_WORDS}
    if len(families) != 1:
        return frozenset()
    (family,) = families
    return frozenset({family, *_FAMILY_GROUPS.get(family, ())})


# --- evidence -------------------------------------------------------------------


def _find(words: tuple[str, ...], phrase: tuple[str, ...], guarded: bool) -> bool:
    size = len(phrase)
    for i in range(len(words) - size + 1):
        if words[i : i + size] != phrase:
            continue
        if guarded and (
            (i > 0 and words[i - 1] in _NOT_BEFORE)
            or (i + size < len(words) and words[i + size] in _NOT_AFTER)
        ):
            continue
        return True
    return False


def _matched(
    words: tuple[str, ...],
    table: Mapping[str, tuple[tuple[str, ...], ...]],
    guarded: bool = False,
) -> set[str]:
    return {
        slug
        for slug, phrases in table.items()
        if any(_find(words, phrase, guarded) for phrase in phrases)
    }


@dataclass(frozen=True)
class GarmentEvidence:
    """Normalized characteristics per category; `known` holds the categories a
    structured variant option stated, so absence there is verified."""

    values: Mapping[ClothingCategory, frozenset[str]]
    known: frozenset[ClothingCategory]
    archetypes: frozenset[Archetype] = frozenset()
    # the words each category was read from, for free-text preferences
    texts: Mapping[ClothingCategory, tuple[str, ...]] = field(
        default_factory=lambda: MappingProxyType({})
    )


def garment_evidence(
    product: CatalogProduct, variant: CatalogVariant | None
) -> GarmentEvidence:
    title = _words(product.title)
    structured: dict[ClothingCategory, str] = {}
    for name, value in variant.options.items() if variant is not None else ():
        category = _OPTION_CATEGORY.get(name.strip().casefold())
        if category is not None and value.strip():
            structured.setdefault(category, value)

    values: dict[ClothingCategory, frozenset[str]] = {}
    texts: dict[ClothingCategory, tuple[str, ...]] = {}
    known: set[ClothingCategory] = set()

    def source(category: ClothingCategory) -> tuple[tuple[str, ...], bool]:
        if category in structured:
            return _words(structured[category]), True
        return title, False

    # colour: a whole variant label, else an unambiguous phrase in the title
    if "colour" in structured:
        colours = _colour_values(structured["colour"], title=False) or _colour_values(
            structured["colour"], title=True
        )
        if colours:
            known.add("colour")
    else:
        colours = _colour_values(product.title, title=True)
    if colours:
        values["colour"] = colours

    words, verified = source("material")
    materials = _matched(words, _MATERIALS, guarded=True)
    # the alias itself too, so "suede" stated as free text matches suede
    materials |= {
        " ".join(phrase)
        for phrases in _MATERIALS.values()
        for phrase in phrases
        if _find(words, phrase, True)
    }
    texts["material"] = words
    if materials:
        values["material"] = frozenset(materials)
    if verified and materials:
        known.add("material")

    words, verified = source("silhouette")
    silhouettes = _matched(words, _SILHOUETTES)
    texts["silhouette"] = words
    if silhouettes:
        values["silhouette"] = frozenset(silhouettes)
    if verified and silhouettes:
        known.add("silhouette")

    aesthetics = _matched(title, _AESTHETICS)
    texts["aesthetic"] = title
    if aesthetics:
        values["aesthetic"] = frozenset(aesthetics)

    archetypes = {a for a in silhouettes if a in ARCHETYPES}
    archetypes |= _matched(title, _DETAILS)  # type: ignore[arg-type]
    if "lace" in materials:
        archetypes.add("romantic")
    return GarmentEvidence(
        values=MappingProxyType(values),
        known=frozenset(known),
        archetypes=frozenset(archetypes),  # type: ignore[arg-type]
        texts=MappingProxyType(texts),
    )


# --- rank context and scoring -------------------------------------------------


class RankPreference(BaseModel):
    model_config = _MODEL

    category: ClothingCategory
    value: str
    polarity: PreferencePolarity
    source: Literal["direct", "quiz"]


class GarmentRankContext(BaseModel):
    """The normalized criteria a search ranks by, kept with the search."""

    model_config = _MODEL

    season: Season | None = None
    preferences: tuple[RankPreference, ...] = ()
    affinities: tuple[Affinity, ...] = ()
    mode: Literal["exact", "style"] = "style"


@dataclass(frozen=True)
class StyleMatch:
    score: float
    reasons: tuple[str, ...]
    unverified: tuple[str, ...]
    excluded: bool


_QUIZ_CATEGORY = {
    "colours": "colour",
    "materials": "material",
    "silhouette": "silhouette",
    "aesthetics": "aesthetic",
}


def _labels() -> dict[tuple[str, str], str]:
    labels: dict[tuple[str, str], str] = {}
    for question in QUIZ.questions:
        category = _QUIZ_CATEGORY.get(question.id)
        if category is None:
            continue
        for option in question.options:
            slug = option.id.split(".", 1)[1]
            label = option.label
            if category == "silhouette":
                label = f"{label} silhouette"
            labels[(category, slug)] = label
    return labels


_LABELS = MappingProxyType(_labels())


def quiz_preference(
    option_id: str, polarity: PreferencePolarity
) -> RankPreference | None:
    """A quiz option id ("materials.leather") as a quiz-sourced preference."""
    question, _, slug = option_id.partition(".")
    category = _QUIZ_CATEGORY.get(question)
    if category is None or not slug:
        return None
    return RankPreference(
        category=category,  # type: ignore[arg-type]
        value=slug,
        polarity=polarity,
        source="quiz",
    )


def _identity(category: str, value: str) -> tuple[str, str]:
    return category, normalize_value(category, value).casefold()


def _label(category: str, value: str) -> str:
    slug = normalize_value(category, value)
    known = _LABELS.get((category, slug))
    if known is not None:
        return known
    text = " ".join(value.split())
    return text[:1].upper() + text[1:]


def _evidenced(evidence: GarmentEvidence, category: str, value: str) -> bool:
    if category == "brand":
        # no brand field is exposed and the seller is not the brand
        return False
    slug = normalize_value(category, value).casefold()
    have = evidence.values.get(category, frozenset())  # type: ignore[call-overload]
    if category == "colour":
        if slug in have:
            return True
        shade = resolve_shade(slug)
        if shade is not None:
            return shade in have
        return slug in _FAMILY_WORDS and _family(slug) in have
    if slug in have:
        return True
    if (category, slug) in _LABELS:
        return False
    words = evidence.texts.get(category, ())  # type: ignore[call-overload]
    phrase = _words(slug)
    return bool(phrase) and _find(words, phrase, guarded=category == "material")


def _decisions(
    context: GarmentRankContext,
) -> dict[tuple[str, str], RankPreference]:
    """One decision per characteristic: direct beats quiz; first stated wins."""
    chosen: dict[tuple[str, str], RankPreference] = {}
    for source in ("direct", "quiz"):
        for pref in context.preferences:
            if pref.source == source:
                chosen.setdefault(_identity(pref.category, pref.value), pref)
    return chosen


def score_garment(
    evidence: GarmentEvidence, context: GarmentRankContext, request: GarmentRequest
) -> StyleMatch:
    decisions = _decisions(context)
    exclusions: dict[tuple[str, str], tuple[str, str]] = {
        _identity(k.category, k.value): (k.category, k.value)
        for k in request.exclusions
    }
    for key, pref in decisions.items():
        if pref.polarity == "exclude":
            exclusions.setdefault(key, (pref.category, pref.value))

    unverified: list[str] = []
    for category, value in exclusions.values():
        if _evidenced(evidence, category, value):
            return StyleMatch(score=0, reasons=(), unverified=(), excluded=True)
        if category not in evidence.known:
            if request.verified_exclusions:
                return StyleMatch(score=0, reasons=(), unverified=(), excluded=True)
            unverified.append(_label(category, value))

    score = 0.0
    reasons: list[str] = []
    for key, pref in decisions.items():
        if key in exclusions or pref.polarity == "exclude":
            continue
        if not _evidenced(evidence, pref.category, pref.value):
            continue
        weight = DIRECT_WEIGHT if pref.source == "direct" else QUIZ_WEIGHT
        if pref.polarity == "like":
            score += weight
            reasons.append(_label(pref.category, pref.value))
        else:
            score -= weight

    shares = sum(
        a.percent / 100
        for a in context.affinities
        if a.archetype in evidence.archetypes
    )
    if shares > 0:
        score += min(ARCHETYPE_CAP, ARCHETYPE_CAP * shares)
        reasons.extend(
            f"{a.archetype.capitalize()} style"
            for a in context.affinities
            if a.archetype in evidence.archetypes and a.percent > 0
        )
    return StyleMatch(
        score=score,
        reasons=tuple(dict.fromkeys(reasons)),
        unverified=tuple(dict.fromkeys(unverified)),
        excluded=False,
    )


_BLENDED: tuple[ClothingCategory, ...] = ("material", "silhouette", "aesthetic")
_TABLES: Mapping[str, Mapping[str, tuple[tuple[str, ...], ...]]] = MappingProxyType(
    {"material": _MATERIALS, "silhouette": _SILHOUETTES, "aesthetic": _AESTHETICS}
)
MAX_QUERY_TERMS = 2


def query_terms(
    query: str, context: GarmentRankContext, request: GarmentRequest | None = None
) -> tuple[str, ...]:
    """Up to two liked material/silhouette/aesthetic words to add to an open search.

    An exact search keeps its own words. A category the query already names is
    left to the query, and a characteristic the request excludes is never added,
    so a liked term never contradicts what was asked for. (A profile avoid or
    exclude for the same characteristic already outranks the like.)
    """
    if context.mode == "exact":
        return ()
    excluded = {
        _identity(k.category, k.value)
        for k in (request.exclusions if request is not None else ())
    }
    words = _words(query)
    named = {
        category
        for category in _BLENDED
        if _matched(words, _TABLES[category], guarded=category == "material")
    }
    terms: list[str] = []
    for key, pref in _decisions(context).items():
        if len(terms) == MAX_QUERY_TERMS:
            break
        if pref.polarity != "like" or pref.category not in _BLENDED:
            continue
        if key in excluded:
            continue
        if pref.category in named:
            continue
        word = _QUERY_WORD.get(
            (pref.category, normalize_value(pref.category, pref.value))
        )
        if word is None or _find(words, _words(word), False) or word in terms:
            continue
        terms.append(word)
        named.add(pref.category)
    return tuple(terms)
