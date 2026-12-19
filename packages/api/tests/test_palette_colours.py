import re
from pathlib import Path
from statistics import median

import pytest
from coolhunter_api.domain.colour import srgb_to_lab
from coolhunter_api.domain.palette_colours import SHADES
from coolhunter_api.domain.palette_match import (
    PaletteFit,
    matches_requested_colour,
    palette_fit,
    resolve_shade,
)
from coolhunter_api.domain.profile import NEUTRALS, PALETTES, Season


def _lab(name):
    value = SHADES[name].hex
    return srgb_to_lab(tuple(int(value[i : i + 2], 16) / 255 for i in (1, 3, 5)))


def test_registry_covers_every_palette_and_neutral():
    assert set(sum(PALETTES.values(), ()) + sum(NEUTRALS.values(), ())) <= set(SHADES)
    assert SHADES["raspberry"].hex != SHADES["magenta"].hex
    assert SHADES["muted rust"].hex == "#a66a50"
    assert SHADES["dusty salmon"].hex == "#c38e80"
    assert SHADES["muted terracotta"].hex == "#b17b68"
    assert SHADES["muted olive"].hex == "#82835f"
    assert SHADES["muted teal"].hex == "#6c9690"


def test_palette_dimension_relationships():
    chroma = lambda season: median(_lab(name).chroma for name in PALETTES[season])
    lightness = lambda season: median(_lab(name).L for name in PALETTES[season])
    assert chroma(Season.SOFT_AUTUMN) < chroma(Season.WARM_AUTUMN)
    assert chroma(Season.SOFT_SUMMER) < chroma(Season.COOL_SUMMER)
    assert chroma(Season.BRIGHT_SPRING) > chroma(Season.WARM_SPRING)
    assert chroma(Season.BRIGHT_WINTER) > chroma(Season.COOL_WINTER)
    assert lightness(Season.LIGHT_SPRING) > lightness(Season.DEEP_AUTUMN)
    assert lightness(Season.LIGHT_SUMMER) > lightness(Season.DEEP_WINTER)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("  Sage-Green ", "sage"),
        ("electric blue", "electric blue"),
        ("icy pastel pink", "icy pink"),
        ("pale lilac", "lavender"),
        ("green", None),
        ("bright green", None),
        ("purple haze 123", None),
        ("sage / emerald", None),
    ],
)
def test_resolves_specific_shades(text, expected):
    assert resolve_shade(text) == expected


def test_whole_phrase_title_fallback():
    assert resolve_shade("A tailored coat", title=True) is None
    assert resolve_shade("A muted olive coat", title=True) == "muted olive"
    assert resolve_shade("Sage green and ruby red coat", title=True) is None
    assert resolve_shade("Sage green and red coat", title=True) is None


def test_season_fit_preserves_uncertainty():
    season = Season.SOFT_AUTUMN
    assert palette_fit("sage green", season) == PaletteFit.MATCH
    assert palette_fit("vivid emerald", season) == PaletteFit.CLASH
    assert palette_fit("green", season) == PaletteFit.UNKNOWN
    assert palette_fit("brand specific tone", season) == PaletteFit.UNKNOWN
    assert palette_fit("sage", None) == PaletteFit.UNKNOWN


def test_hex_uses_colour_distance():
    assert palette_fit("#a76b51", Season.SOFT_AUTUMN) == PaletteFit.MATCH
    assert palette_fit("#0047ab", Season.BRIGHT_WINTER) == PaletteFit.MATCH
    assert palette_fit("#0047ab", Season.SOFT_AUTUMN) == PaletteFit.CLASH


def test_web_swatches_are_generated_from_registry():
    root = Path(__file__).resolve().parents[3]
    source = (root / "apps/web/lib/colours.ts").read_text()
    entries = re.findall(
        r'^  (?:"([^"]+)"|([a-z]+)): "(#[0-9a-f]{6})",$', source, re.MULTILINE
    )
    assert {quoted or plain: value for quoted, plain, value in entries} == {
        name: shade.hex for name, shade in SHADES.items()
    }


@pytest.mark.parametrize("name", ["rust", "emerald", "mint", "#b7410e"])
def test_legacy_shade_without_current_membership_is_uncertain(name):
    assert all(palette_fit(name, season) == PaletteFit.UNKNOWN for season in Season)


@pytest.mark.parametrize(
    ("text", "requested", "title"),
    [
        ("warm beige", "beige", False),
        ("bright green", "green", False),
        ("navy blue", "navy", False),
        ("cool teal", "teal", False),
        ("black cherry", "red", False),
        ("Classic Green Coat", "green", True),
        ("Dark olive coat", "olive", True),
    ],
)
def test_explicit_family_request_matches_specific_shades_and_title(
    text, requested, title
):
    assert matches_requested_colour(text, (requested,), title=title)


def test_explicit_family_request_does_not_match_partial_word():
    assert not matches_requested_colour("tailored coat", ("red",), title=True)
