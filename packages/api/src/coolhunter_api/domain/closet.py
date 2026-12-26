"""The garment record: what the closet keeps about one piece the person owns or may buy.

The wear facts of a garment follow from its type and are never stored. Colours are
named from a short closed list, each with a reference value in CIELAB.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import date
from types import MappingProxyType
from typing import Literal, NamedTuple

from pydantic import AwareDatetime, BaseModel, ConfigDict

from coolhunter_api.domain.colour import srgb_to_lab
from coolhunter_api.platform.errors import InvalidGarmentChange

# Unknown keys are ignored, so a record written by a newer release still loads.
_MODEL = ConfigDict(frozen=True, extra="ignore")

type LabTuple = tuple[float, float, float]
Family = Literal[
    "top",
    "shirt",
    "knit",
    "jacket",
    "coat",
    "bottoms",
    "one_piece",
    "shoes",
    "accessory",
]
Reading = Literal["reserved", "queued", "ready", "needs_retake", "failed"]
RetakeReason = Literal["person", "too_alike", "unreadable"]
Pattern = Literal["plain", "striped", "checked", "dotted", "floral", "graphic", "other"]
Material = Literal[
    "leather",
    "denim",
    "cotton",
    "linen",
    "wool",
    "cashmere",
    "silk-satin",
    "velvet",
    "lace",
    "technical",
]
Cover = Literal["torso", "legs", "feet", "head", "accessory"]
Layer = Literal["base", "mid", "outer"]
CorrectableField = Literal["kind.type", "look.colors", "look.pattern"]


class WearFacts(NamedTuple):
    """How a type of garment is worn: formality runs 1 (sport) to 5, warmth 1 to 3."""

    family: Family
    covers: frozenset[Cover]
    layers: frozenset[Layer]
    formality: tuple[int, int]
    warmth: int


def _facts(
    family: Family,
    formality: tuple[int, int],
    warmth: int,
    *layers: Layer,
    covers: tuple[Cover, ...] = ("torso",),
) -> WearFacts:
    return WearFacts(family, frozenset(covers), frozenset(layers), formality, warmth)


def _bottom(formality: tuple[int, int], warmth: int) -> WearFacts:
    return _facts("bottoms", formality, warmth, "base", covers=("legs",))


def _one_piece(formality: tuple[int, int]) -> WearFacts:
    return _facts("one_piece", formality, 1, "base", covers=("torso", "legs"))


def _shoe(formality: tuple[int, int], warmth: int = 1) -> WearFacts:
    return _facts("shoes", formality, warmth, covers=("feet",))


def _accessory(formality: tuple[int, int], cover: Cover = "accessory") -> WearFacts:
    return _facts("accessory", formality, 1, covers=(cover,))


TYPES: Mapping[str, WearFacts] = MappingProxyType(
    {
        "t_shirt": _facts("top", (1, 3), 1, "base"),
        "long_sleeve_tee": _facts("top", (1, 3), 1, "base"),
        "tank_top": _facts("top", (1, 2), 1, "base"),
        "polo": _facts("top", (2, 3), 1, "base"),
        "blouse": _facts("top", (3, 5), 1, "base"),
        "bodysuit": _facts("top", (2, 4), 1, "base"),
        "crop_top": _facts("top", (1, 3), 1, "base"),
        "shirt": _facts("shirt", (2, 5), 1, "base", "mid"),
        "overshirt": _facts("shirt", (2, 3), 2, "mid", "outer"),
        "denim_shirt": _facts("shirt", (2, 3), 2, "base", "mid"),
        "sweater": _facts("knit", (2, 4), 2, "base", "mid"),
        "cardigan": _facts("knit", (2, 4), 2, "mid"),
        "turtleneck": _facts("knit", (2, 4), 2, "base", "mid"),
        "knit_vest": _facts("knit", (2, 4), 2, "mid"),
        "sweatshirt": _facts("knit", (1, 2), 2, "base", "mid"),
        "hoodie": _facts("knit", (1, 2), 2, "mid"),
        "blazer": _facts("jacket", (3, 5), 2, "mid", "outer"),
        "suit_jacket": _facts("jacket", (4, 5), 2, "mid", "outer"),
        "denim_jacket": _facts("jacket", (2, 3), 2, "outer"),
        "leather_jacket": _facts("jacket", (2, 4), 2, "outer"),
        "bomber": _facts("jacket", (1, 3), 2, "outer"),
        "light_jacket": _facts("jacket", (1, 3), 2, "outer"),
        "waistcoat": _facts("jacket", (3, 5), 1, "mid"),
        "coat": _facts("coat", (3, 5), 3, "outer"),
        "trench_coat": _facts("coat", (3, 5), 2, "outer"),
        "parka": _facts("coat", (1, 3), 3, "outer"),
        "puffer": _facts("coat", (1, 3), 3, "outer"),
        "raincoat": _facts("coat", (1, 3), 2, "outer"),
        "jeans": _bottom((2, 3), 2),
        "trousers": _bottom((3, 5), 2),
        "chinos": _bottom((2, 4), 2),
        "cargo_trousers": _bottom((1, 2), 2),
        "leggings": _bottom((1, 2), 1),
        "joggers": _bottom((1, 2), 2),
        "shorts": _bottom((1, 3), 1),
        "skirt": _bottom((2, 5), 1),
        "dress": _one_piece((2, 5)),
        "jumpsuit": _one_piece((2, 4)),
        "sneakers": _shoe((1, 3)),
        "loafers": _shoe((3, 5)),
        "derby_shoes": _shoe((3, 5)),
        "boots": _shoe((2, 3), 2),
        "ankle_boots": _shoe((2, 4), 2),
        "heels": _shoe((3, 5)),
        "flats": _shoe((2, 4)),
        "sandals": _shoe((1, 3)),
        "belt": _accessory((2, 5)),
        "scarf": _accessory((2, 5)),
        "hat": _accessory((2, 4), "head"),
        "cap": _accessory((1, 2), "head"),
        "bag": _accessory((2, 5)),
        "tie": _accessory((4, 5)),
        "gloves": _accessory((2, 5)),
    }
)

DETAILS: frozenset[str] = frozenset(
    {
        "buttons",
        "zip",
        "chest pockets",
        "collar",
        "hood",
        "ruffles",
        "pleats",
        "embroidery",
        "sequins",
        "studs",
        "metallic hardware",
        "fringe",
        "cut-outs",
        "logo",
        "distressed",
        "sheer",
    }
)

# name -> reference hex; the order breaks ties, and the neutrals come first
COLOURS: Mapping[str, str] = MappingProxyType(
    {
        "black": "#111111",
        "white": "#ffffff",
        "ivory": "#f6f0dc",
        "grey": "#8c8c8c",
        "navy": "#1f2a44",
        "denim": "#4f6d8f",
        "beige": "#d8c3a5",
        "brown": "#6b4a32",
        "red": "#c0232c",
        "burgundy": "#6d1a2d",
        "pink": "#eba3b8",
        "orange": "#e2762b",
        "yellow": "#f0cc3e",
        "olive": "#6b6b2f",
        "green": "#2f7d4a",
        "teal": "#1f7a7a",
        "light blue": "#a9c8e6",
        "blue": "#2456b8",
        "lilac": "#b9a3d6",
        "purple": "#5b2a7a",
    }
)
NEUTRAL_NAMES: frozenset[str] = frozenset(list(COLOURS)[:8])


def lab_of(hex_value: str) -> LabTuple:
    """The CIELAB value of an sRGB colour written as #rrggbb."""
    lab = srgb_to_lab([byte / 255 for byte in bytes.fromhex(hex_value[1:])])
    return (lab.L, lab.a, lab.b)


_REFERENCES: Mapping[str, LabTuple] = MappingProxyType(
    {name: lab_of(hex_value) for name, hex_value in COLOURS.items()}
)


def nearest_colour_name(lab: LabTuple) -> str:
    return min(_REFERENCES, key=lambda name: math.dist(_REFERENCES[name], lab))


class GarmentColour(BaseModel):
    model_config = _MODEL

    name: str
    lab: LabTuple
    share: float


class Kind(BaseModel):
    """What the garment is. `type` is None when only the family can be told."""

    model_config = _MODEL

    family: Family | None = None
    type: str | None = None


class Look(BaseModel):
    model_config = _MODEL

    colors: tuple[GarmentColour, ...] = ()
    pattern: Pattern | None = None
    details: tuple[str, ...] = ()
    material: Material | None = None


class Answer[T](BaseModel):
    model_config = _MODEL

    value: T
    asked_on: date


class Owner(BaseModel):
    """What only the person can say; a reading never writes it."""

    model_config = _MODEL

    still_wears: Answer[bool] | None = None
    fit: Answer[Literal["good", "poor"]] | None = None
    keep_anyway: bool = False
    checked: bool = False


class Garment(BaseModel):
    model_config = _MODEL

    id: str
    schema_version: int = 1
    status: Literal["owned", "candidate"] = "owned"
    reading: Reading = "reserved"
    retake_reason: RetakeReason | None = None
    allow_print: bool = False
    kind: Kind = Kind()
    look: Look = Look()
    owner: Owner = Owner()
    corrected: tuple[CorrectableField, ...] = ()
    cutout: str | None = None
    created_at: AwareDatetime


def main_colour(garment: Garment) -> GarmentColour | None:
    """The colour with the largest share; a tie goes to the earlier name in COLOURS.

    A stored name that is no longer listed ranks after every listed one.
    """
    order = list(COLOURS)
    return max(
        garment.look.colors,
        key=lambda colour: (
            colour.share,
            -(order.index(colour.name) if colour.name in order else len(order)),
        ),
        default=None,
    )


def apply_reading(
    garment: Garment, kind: Kind, look: Look, cutout: str | None
) -> Garment:
    """The garment as read from its photo, keeping whatever the person corrected."""
    if "kind.type" in garment.corrected:
        kind = garment.kind
    kept: dict[str, object] = {}
    if "look.colors" in garment.corrected:
        kept["colors"] = garment.look.colors
    if "look.pattern" in garment.corrected:
        kept["pattern"] = garment.look.pattern
    return garment.model_copy(
        update={
            "reading": "ready",
            "retake_reason": None,
            "kind": kind,
            "look": look.model_copy(update=kept),
            "cutout": cutout,
        }
    )


def correct(
    garment: Garment,
    *,
    type: str | None = None,
    color: str | None = None,
    pattern: Pattern | None = None,
) -> Garment:
    """The garment with the person's fixes, each marked so no reading undoes it."""
    kind = garment.kind
    look: dict[str, object] = {}
    fields: list[CorrectableField] = []
    if type is not None:
        if type not in TYPES:
            raise InvalidGarmentChange("unknown garment type")
        kind = Kind(family=TYPES[type].family, type=type)
        fields.append("kind.type")
    if color is not None:
        if color not in COLOURS:
            raise InvalidGarmentChange("unknown colour")
        look["colors"] = (GarmentColour(name=color, lab=_REFERENCES[color], share=1.0),)
        fields.append("look.colors")
    if pattern is not None:
        look["pattern"] = pattern
        fields.append("look.pattern")
    return garment.model_copy(
        update={
            "kind": kind,
            "look": garment.look.model_copy(update=look),
            "corrected": tuple(dict.fromkeys((*garment.corrected, *fields))),
        }
    )
