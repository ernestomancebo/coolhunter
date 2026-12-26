"""The closet's rules: what is off, each garment's verdict and tip, and the gaps.

Pure and deterministic. Nothing is stored: a verdict is worked out on each read.
What cannot be told is never off and never short of ideal.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Literal, NamedTuple

from pydantic import BaseModel, ConfigDict

from coolhunter_api.domain.closet import (
    NEUTRAL_NAMES,
    TYPES,
    Family,
    Garment,
    LabTuple,
    Layer,
    WearFacts,
    lab_of,
    main_colour,
    nearest_colour_name,
)
from coolhunter_api.domain.palette_colours import SHADES
from coolhunter_api.domain.profile import NEUTRALS, PALETTES, Gender, Profile, Season
from coolhunter_api.domain.style_quiz import QUIZ

_MODEL = ConfigDict(frozen=True, extra="forbid")

# CIE76 distances to the nearest shade of the season's palette and neutrals
CLASH_DISTANCE = 35.0
IDEAL_DISTANCE = 15.0

Verdict = Literal["stay", "combine", "upgrade", "go"]


class Tip(BaseModel):
    model_config = _MODEL

    text: str
    garment_id: str | None = None


class Judgement(BaseModel):
    model_config = _MODEL

    verdict: Verdict
    reason: str
    tip: Tip | None = None


class Taste(BaseModel):
    """What the profile says that bears on the closet."""

    model_config = _MODEL

    season: Season | None = None
    avoided: frozenset[str] = frozenset()
    gender: Gender | None = None


class Gap(BaseModel):
    model_config = _MODEL

    role: str
    label: str
    text: str


class Role(NamedTuple):
    """One basic: a plain garment of these types, optionally narrowed by colour."""

    id: str
    label: str
    types: frozenset[str]
    colour: Literal["any", "near_white", "neutral", "dark"] = "any"


def _role(
    id: str,
    label: str,
    *types: str,
    colour: Literal["any", "near_white", "neutral", "dark"] = "any",
) -> Role:
    return Role(id, label, frozenset(types), colour)


ROLES: tuple[Role, ...] = (
    _role("white_shirt", "White shirt", "shirt", "blouse", colour="near_white"),
    _role(
        "neutral_tee",
        "Plain tee in a neutral",
        "t_shirt",
        "long_sleeve_tee",
        colour="neutral",
    ),
    _role(
        "plain_knit",
        "Plain knit",
        "sweater",
        "cardigan",
        "turtleneck",
        "knit_vest",
    ),
    _role("dark_jeans", "Dark jeans", "jeans", colour="dark"),
    _role(
        "neutral_trousers",
        "Neutral trousers",
        "trousers",
        "chinos",
        colour="neutral",
    ),
    _role("blazer", "Blazer or tailored jacket", "blazer", "suit_jacket"),
    _role(
        "coat",
        "Coat or weatherproof jacket",
        *(name for name, facts in TYPES.items() if facts.family == "coat"),
    ),
    _role("clean_sneakers", "Clean, plain sneakers", "sneakers"),
    _role(
        "smart_shoes",
        "Smart shoes",
        "loafers",
        "derby_shoes",
        "ankle_boots",
        "heels",
        "flats",
    ),
    _role("dress_or_skirt", "Simple dress or skirt", "dress", "skirt"),
)

# avoid option id -> how a reason names it
_AVOIDABLE: Mapping[str, str] = MappingProxyType(
    {
        option.id: {
            "colours.neutral": "neutral colours",
            "colours.earthy": "earthy colours",
            "colours.pastel": "pastel colours",
            "colours.vibrant": "vibrant colours",
        }.get(option.id, option.label.lower())
        for question in QUIZ.questions
        if question.id in ("colours", "materials")
        for option in question.options
    }
)

_TYPE_NAMES: Mapping[str, str] = MappingProxyType(
    {"t_shirt": "T-shirt", "long_sleeve_tee": "long-sleeve tee"}
)

_SHADE_LABS: Mapping[Season, tuple[tuple[str, LabTuple], ...]] = MappingProxyType(
    {
        season: tuple(
            (name, lab_of(SHADES[name].hex))
            for name in (*NEUTRALS[season], *PALETTES[season])
        )
        for season in Season
    }
)


def taste_of(profile: Profile) -> Taste:
    style = profile.personal_style
    return Taste(
        season=profile.colour.season if profile.colour else None,
        avoided=frozenset(style.result.avoided) if style else frozenset(),
        gender=profile.gender.value if profile.gender else None,
    )


def _facts(garment: Garment) -> WearFacts | None:
    """How the garment is worn; None when its type cannot be told."""
    return TYPES.get(garment.kind.type or "")


def _on_torso(garment: Garment) -> bool:
    facts = _facts(garment)
    return facts is not None and "torso" in facts.covers


def _in_group(option: str, name: str, lab: LabTuple) -> bool:
    lightness, chroma = lab[0], math.hypot(lab[1], lab[2])
    match option:
        case "colours.black-and-dark":
            return lightness < 30
        case "colours.neutral":
            return chroma < 12 and lightness >= 30
        case "colours.earthy":
            earthy = name in ("beige", "brown", "olive", "orange")
            return earthy and lightness < 75 and chroma >= 12
        case "colours.pastel":
            return lightness >= 75 and 8 <= chroma <= 35
        case "colours.vibrant":
            return chroma >= 60
        case "colours.jewel":
            return 25 <= lightness <= 50 and chroma >= 35
        case _:
            return False


def _avoided_colour(name: str, lab: LabTuple, taste: Taste) -> str | None:
    """The first avoided colour group the colour belongs to, in the quiz's order."""
    return next(
        (
            option
            for option in _AVOIDABLE
            if option in taste.avoided and _in_group(option, name, lab)
        ),
        None,
    )


def _avoided_thing(garment: Garment, taste: Taste) -> str | None:
    """What the person said to avoid that this garment shows; colour comes first."""
    colour = main_colour(garment)
    if colour is not None:
        option = _avoided_colour(colour.name, colour.lab, taste)
        if option is not None:
            return _AVOIDABLE[option]
    if garment.look.material is None:
        return None
    option = f"materials.{garment.look.material}"
    return _AVOIDABLE.get(option) if option in taste.avoided else None


def _further_than(garment: Garment, season: Season | None, limit: float) -> bool:
    """Whether a garment worn near the face is further than `limit` from every shade."""
    colour = main_colour(garment)
    if season is None or colour is None or not _on_torso(garment):
        return False
    return all(math.dist(colour.lab, lab) > limit for _, lab in _SHADE_LABS[season])


def _clashes(garment: Garment, season: Season | None) -> bool:
    colour = main_colour(garment)
    if colour is None or colour.name in NEUTRAL_NAMES:
        return False
    return _further_than(garment, season, CLASH_DISTANCE)


def is_off(garment: Garment, taste: Taste) -> bool:
    return _avoided_thing(garment, taste) is not None or _clashes(garment, taste.season)


def is_ideal(garment: Garment, taste: Taste) -> bool:
    return not is_off(garment, taste) and not _further_than(
        garment, taste.season, IDEAL_DISTANCE
    )


def _fills(role: Role, garment: Garment) -> bool:
    if garment.look.pattern != "plain" or garment.kind.type not in role.types:
        return False
    if role.colour == "any":
        return True
    colour = main_colour(garment)
    if colour is None:
        return False
    if role.colour == "near_white":
        return colour.name in ("white", "ivory")
    if role.colour == "neutral":
        return colour.name in NEUTRAL_NAMES
    return colour.lab[0] < 40


def roles_filled_by(garment: Garment) -> tuple[str, ...]:
    return tuple(role.id for role in ROLES if _fills(role, garment))


def _patterned(garment: Garment) -> bool:
    return garment.look.pattern not in (None, "plain")


def _of(*families: Family) -> frozenset[str]:
    return frozenset(name for name, facts in TYPES.items() if facts.family in families)


_ON_LEGS = frozenset(name for name, facts in TYPES.items() if "legs" in facts.covers)
_ON_COATS = _of("coat", "jacket") - {"waistcoat"}

# shoe or accessory type -> the clothing types it can go with
_GOES_WITH: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        **dict.fromkeys(
            ("loafers", "derby_shoes", "boots", "ankle_boots", "heels", "flats"),
            _ON_LEGS,
        ),
        # not with suit trousers, which formality overlap alone would allow
        **dict.fromkeys(("sneakers", "sandals"), _ON_LEGS - {"trousers"}),
        # every bottom with a waist to belt, and the one-pieces
        "belt": _ON_LEGS - {"leggings", "joggers"},
        "tie": frozenset({"shirt", "denim_shirt"}),
        **dict.fromkeys(("scarf", "gloves", "hat"), _ON_COATS),
        "cap": _of("top", "knit", "jacket", "coat"),
        "bag": frozenset(
            name for name, facts in TYPES.items() if facts.covers & {"torso", "legs"}
        ),
    }
)


def pairs(a: Garment, b: Garment) -> bool:
    """Whether two garments can be worn together."""
    first, second = _facts(a), _facts(b)
    if first is None or second is None or (_patterned(a) and _patterned(b)):
        return False
    (low, high), (other_low, other_high) = first.formality, second.formality
    if low > other_high or other_low > high:
        return False
    types = (a.kind.type or "", b.kind.type or "")
    for item, other in (types, types[::-1]):
        if item in _GOES_WITH:
            # no shoe or accessory is in any row, so two of them never pair
            return other in _GOES_WITH[item]
    whole = {"torso", "legs"}
    # a one-piece already covers both, so only an added layer goes with it
    one_piece = whole <= first.covers or whole <= second.covers
    if not one_piece and whole <= first.covers | second.covers:
        return True
    both_on_torso = "torso" in first.covers and "torso" in second.covers
    # either one has a layer the other lacks
    return both_on_torso and first.layers != second.layers


_DEPTH: Mapping[Layer, int] = MappingProxyType({"base": 0, "mid": 1, "outer": 2})


def _goes_over(outer: Garment, inner: Garment) -> bool:
    above, below = _facts(outer), _facts(inner)
    if above is None or below is None or "torso" not in above.covers:
        return False
    return max(_DEPTH[layer] for layer in above.layers) > max(
        _DEPTH[layer] for layer in below.layers
    )


def _worn(garment: Garment) -> bool | None:
    answer = garment.owner.still_wears
    return None if answer is None else answer.value


def _leaving(garment: Garment, taste: Taste) -> bool:
    """Whether a well-fitting garment is "go", told without asking for its tip."""
    return (
        _worn(garment) is False
        and is_off(garment, taste)
        and not garment.owner.keep_anyway
        and not roles_filled_by(garment)
    )


def _can_partner(other: Garment, taste: Taste) -> bool:
    fit = other.owner.fit
    return (
        other.status == "owned"
        and other.reading == "ready"
        and fit is not None
        and fit.value == "good"
        and not _leaving(other, taste)
    )


def _named(garment: Garment) -> str:
    type = garment.kind.type or ""
    name = _TYPE_NAMES.get(type, type.replace("_", " "))
    colour = main_colour(garment)
    if colour is None or name.startswith(f"{colour.name} "):
        return name
    return f"{colour.name} {name}"


def _naming_order(garment: Garment) -> int:
    """A tip names clothing first, then shoes, then accessories."""
    facts = _facts(garment)
    family = None if facts is None else facts.family
    return {"shoes": 1, "accessory": 2}.get(family or "", 0)


def _pairing_tip(
    garment: Garment, closet: Sequence[Garment], taste: Taste
) -> Tip | None:
    partners = [
        other
        for other in closet
        if other.id != garment.id
        and _can_partner(other, taste)
        and pairs(garment, other)
    ]
    if not partners:
        return Tip(text="Nothing in your closet goes with it yet.")
    near_face = _clashes(garment, taste.season)

    def covers_it(other: Garment) -> bool:
        return (
            near_face
            and _goes_over(other, garment)
            and not _clashes(other, taste.season)
        )

    best = min(
        partners,
        key=lambda other: (
            _naming_order(other),
            not covers_it(other),
            is_off(other, taste),
            not is_ideal(other, taste),
            not _worn(other),
            other.id,
        ),
    )
    text = (
        f"Keep it away from your face: layer it under your {_named(best)}."
        if covers_it(best)
        else f"Wear it with your {_named(best)}."
    )
    return Tip(text=text, garment_id=best.id)


def _next_time_tip(garment: Garment, taste: Taste) -> Tip | None:
    """The shade to buy next, when it is the colour that falls short."""
    colour = main_colour(garment)
    if colour is None or taste.season is None:
        return None
    if not (
        _avoided_colour(colour.name, colour.lab, taste)
        or _further_than(garment, taste.season, IDEAL_DISTANCE)
    ):
        return None
    shades = [
        (math.dist(colour.lab, lab), name)
        for name, lab in _SHADE_LABS[taste.season]
        if not _avoided_colour(nearest_colour_name(lab), lab, taste)
    ]
    return Tip(text=f"Next time, try {min(shades)[1]}.") if shades else None


def _off_reason(garment: Garment, taste: Taste, *, worn: bool) -> str:
    thing = _avoided_thing(garment, taste)
    if worn:
        because = (
            "it isn't your best colour"
            if thing is None
            else f"you'd rather avoid {thing}"
        )
        return f"You wear it, though {because}."
    because = "it isn't your colour" if thing is None else f"you'd rather avoid {thing}"
    return f"You don't wear it, and {because}."


def judge(
    garment: Garment, closet: Sequence[Garment], taste: Taste
) -> Judgement | None:
    """The first matching row of the verdict table; None until it can be told."""
    fit, worn = garment.owner.fit, _worn(garment)
    if garment.reading != "ready" or fit is None or worn is None:
        return None
    if garment.owner.keep_anyway:
        return Judgement(verdict="stay", reason="You chose to keep it.")
    if fit.value == "poor":
        return Judgement(verdict="go", reason="It doesn't fit well.")
    if roles_filled_by(garment):
        ideal = is_ideal(garment, taste)
        if worn:
            return Judgement(
                verdict="stay",
                reason="A basic you still wear.",
                tip=None if ideal else _next_time_tip(garment, taste),
            )
        if not ideal:
            return Judgement(
                verdict="upgrade",
                reason="A useful basic, but not your best shade or style. "
                "Keep it until you find a better one.",
            )
    off = is_off(garment, taste)
    if worn and not off:
        return Judgement(verdict="stay", reason="You still wear it.")
    if not worn and off:
        return Judgement(verdict="go", reason=_off_reason(garment, taste, worn=False))
    return Judgement(
        verdict="combine",
        reason=_off_reason(garment, taste, worn=True)
        if off
        else "It suits you, but you don't wear it.",
        tip=_pairing_tip(garment, closet, taste),
    )


def shown_roles(taste: Taste, choices: Mapping[str, bool]) -> tuple[str, ...]:
    """The roles to look for: the person's own choice, else the default."""
    dress = taste.gender in ("female", "non-binary")
    return tuple(
        role.id
        for role in ROLES
        if choices.get(role.id, dress if role.id == "dress_or_skirt" else True)
    )


def _gap_text(role: Role, owned: Sequence[Garment], taste: Taste) -> str:
    if any(
        _fills(role, g) and g.owner.fit is not None and g.owner.fit.value == "poor"
        for g in owned
    ):
        return "Yours doesn't fit any more."
    if role.id != "white_shirt":
        return f"You have no {role.label.lower()}."
    text = "You have no plain white shirt."
    if taste.season is None:
        return text
    near_white = next(
        name for name, _ in _SHADE_LABS[taste.season] if SHADES[name].family == "white"
    )
    return f"{text} Look for {near_white}."


def find_gaps(
    closet: Sequence[Garment], taste: Taste, choices: Mapping[str, bool]
) -> tuple[Gap, ...]:
    """Every shown role that no garment fills, in table order."""
    owned = [g for g in closet if g.status == "owned"]
    filled: set[str] = set()
    for garment in owned:
        judgement = judge(garment, owned, taste)
        # a garment kept although it does not fit still cannot be worn
        if (
            judgement is not None
            and judgement.verdict != "go"
            and garment.owner.fit is not None
            and garment.owner.fit.value == "good"
        ):
            filled.update(roles_filled_by(garment))
    shown = shown_roles(taste, choices)
    return tuple(
        Gap(role=role.id, label=role.label, text=_gap_text(role, owned, taste))
        for role in ROLES
        if role.id in shown and role.id not in filled
    )
