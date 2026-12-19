"""Conservative compatibility between catalog shades and a seasonal palette.

Colour families alone cannot resolve shades. For a numeric colour, a nearby
representative swatch is a heuristic, not a calibrated styling judgment.
"""

import math
import re
from enum import IntEnum
from types import MappingProxyType

from coolhunter_api.domain.colour import Lab, srgb_to_lab
from coolhunter_api.domain.palette_colours import SHADES
from coolhunter_api.domain.profile import NEUTRALS, PALETTES, Season

_WORD = re.compile(r"[a-z0-9]+")
_HEX = re.compile(r"#[0-9a-fA-F]{6}")
_FAMILIES = frozenset(
    {
        "red",
        "pink",
        "orange",
        "yellow",
        "green",
        "blue",
        "purple",
        "brown",
        "gray",
        "grey",
        "white",
        "beige",
        "teal",
    }
)
# A deliberately conservative product heuristic in CIE76 units, not a season boundary.
_MAX_SWATCH_DISTANCE = 12.0


class PaletteFit(IntEnum):
    MATCH = 0
    UNKNOWN = 1
    CLASH = 2


def _words(text: str) -> tuple[str, ...]:
    return tuple(_WORD.findall(text.casefold()))


_ALIASES = MappingProxyType(
    {
        _words(alias): name
        for name, shade in SHADES.items()
        for alias in (name, *shade.aliases)
        if alias not in _FAMILIES
    }
)
_PHRASES = tuple(sorted(_ALIASES, key=len, reverse=True))
_ACTIVE_SHADES = frozenset(
    name
    for palettes in (PALETTES, NEUTRALS)
    for names in palettes.values()
    for name in names
)


def resolve_shade(text: str, *, title: bool = False) -> str | None:
    """Resolve a whole variant label, or an unambiguous phrase in a title."""
    words = _words(text)
    if not title:
        return _ALIASES.get(words)
    names: set[str] = set()
    index = 0
    while index < len(words):
        phrase = next((p for p in _PHRASES if words[index : index + len(p)] == p), None)
        if phrase is None:
            if words[index] in _FAMILIES:
                return None
            index += 1
        else:
            names.add(_ALIASES[phrase])
            index += len(phrase)
    return next(iter(names)) if len(names) == 1 else None


def _lab(hex_value: str) -> Lab:
    rgb = tuple(int(hex_value[i : i + 2], 16) / 255 for i in (1, 3, 5))
    return srgb_to_lab(rgb)


_SWATCH_LABS = MappingProxyType(
    {name: _lab(shade.hex) for name, shade in SHADES.items()}
)


def _nearest_shades(hex_value: str) -> set[str]:
    colour = _lab(hex_value)
    distances = {
        name: math.dist((colour.L, colour.a, colour.b), (lab.L, lab.a, lab.b))
        for name, lab in _SWATCH_LABS.items()
    }
    closest = min(distances.values())
    if closest > _MAX_SWATCH_DISTANCE:
        return set()
    return {
        name
        for name, distance in distances.items()
        if math.isclose(distance, closest, abs_tol=1e-9)
    }


def palette_fit(text: str, season: Season | None, *, title: bool = False) -> PaletteFit:
    """Match, uncertain, or clash. Unknown and ambiguous labels remain uncertain."""
    if season is None:
        return PaletteFit.UNKNOWN
    value = text.strip()
    if not title and _HEX.fullmatch(value):
        shades = _nearest_shades(value)
    else:
        resolved = resolve_shade(value, title=title)
        shades = {resolved} if resolved else set()
    if not shades or not shades <= _ACTIVE_SHADES:
        return PaletteFit.UNKNOWN
    palette = set(PALETTES[season]) | set(NEUTRALS[season])
    if shades <= palette:
        return PaletteFit.MATCH
    if shades.isdisjoint(palette):
        return PaletteFit.CLASH
    return PaletteFit.UNKNOWN


def matches_requested_colour(
    text: str, requested: tuple[str, ...], *, title: bool = False
) -> bool:
    """Keep explicit shade or family requests ahead of seasonal preferences."""
    if not requested:
        return True
    words = _words(text)
    shade = resolve_shade(text, title=title)
    for value in requested:
        asked = _words(value)
        if asked and (
            words == asked
            or title
            and any(words[i : i + len(asked)] == asked for i in range(len(words)))
        ):
            return True
        if shade is None:
            continue
        if shade == resolve_shade(value):
            return True
        family = " ".join(asked).replace("grey", "gray")
        if family in _FAMILIES and (
            family == SHADES[shade].family or family in _words(shade)
        ):
            return True
    return False
