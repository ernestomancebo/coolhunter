"""The Colour study's measurements: from mean region colours to one of 12 Seasons.

The pipeline is pure arithmetic, so the same samples always give the same Season:

    RegionSamples -> white_balance -> srgb_to_lab -> measure -> ColourReadout
    ColourReadout + StudyAnswers -> season_from -> Season

Colours come in as sRGB-encoded floats in 0..1 (an 8-bit adapter divides by 255).
Only the ColourReadout is kept between turns of the study, never the image.

White balance. With a sheet of white paper in frame, per-channel (von Kries
style) gains in linear RGB turn the paper into neutral white, so every other
region is measured against the paper as the reference white. When the paper is
missing, too dark or too coloured to be white paper, gray-world takes over: gains
that make the image mean neutral, kept within GRAY_WORLD_GAINS so one strong cast
cannot blow a channel up. The result names the method, so playback can say which.

Thresholds (call). Every number below is the builder's first guess, to be tuned
with real selfies; they are module constants so tuning touches nothing else.

- Paper: its brightest channel at least PAPER_MIN_VALUE, and its saturation,
  (max - min) / max, at most PAPER_MAX_SATURATION.
- Undertone: from the skin's CIELAB hue angle, atan2(b*, a*) in degrees. More
  yellow (higher angle) is warm, more red/pink (lower) is cool: cool below
  COOL_BELOW_DEG, warm above WARM_ABOVE_DEG, neutral between. A warm or cool
  reading within BORDERLINE_DEG of that band is borderline.
- Lightness: depth = mean L* of skin and hair; light from LIGHT_FROM, deep below
  DEEP_BELOW, medium between.
- Chroma: clarity = mean C* of skin and iris; clear from CLEAR_FROM, else soft.
- Contrast: spread = max - min L* across skin, hair and iris; low below
  LOW_CONTRAST_BELOW, high from HIGH_CONTRAST_FROM, medium between.

Answers. Gold jewellery and tanning each count +1 toward warm, silver and
burning -1; "both" and "unsure" count 0. A neutral reading becomes warm or cool
when both answers agree, leans that way on one answer, and otherwise leans by
its hue against the middle of the neutral band. A borderline warm or cool
reading softens to the neutral lean on its side only when both answers go
against it. SEASON_RULES then maps the temperature, lightness, chroma and
contrast to a Season; the first matching rule wins.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Annotated, Literal, NamedTuple

from pydantic import BaseModel, ConfigDict, Field

from coolhunter_api.domain.profile import Season

_MODEL = ConfigDict(frozen=True, extra="forbid")

Channel = Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]
RGB = tuple[Channel, Channel, Channel]

Balance = Literal["paper", "gray_world"]
HairSource = Literal["hair", "eyebrows"]
Undertone = Literal["warm", "neutral", "cool"]
Lightness = Literal["light", "medium", "deep"]
Chroma = Literal["soft", "clear"]
Contrast = Literal["low", "medium", "high"]
Temperature = Literal["warm", "warm-neutral", "cool-neutral", "cool"]
Jewellery = Literal["gold", "silver", "both", "unsure"]
Tan = Literal["tans", "burns", "both", "unsure"]

# (call) thresholds; see the module docstring
PAPER_MIN_VALUE = 0.5
PAPER_MAX_SATURATION = 0.30
GRAY_WORLD_GAINS = (1 / 3, 3.0)
COOL_BELOW_DEG = 50.0
WARM_ABOVE_DEG = 58.0
BORDERLINE_DEG = 3.0
LIGHT_FROM = 58.0
DEEP_BELOW = 35.0
CLEAR_FROM = 17.0
LOW_CONTRAST_BELOW = 25.0
HIGH_CONTRAST_FROM = 45.0

# sRGB (D65) linear RGB -> XYZ, and the D65 reference white
_TO_XYZ = (
    (0.4124564, 0.3575761, 0.1804375),
    (0.2126729, 0.7151522, 0.0721750),
    (0.0193339, 0.1191920, 0.9503041),
)
_WHITE = (0.95047, 1.0, 1.08883)
_EPSILON = (6 / 29) ** 3


class RegionSamples(BaseModel):
    """Mean sRGB colour (0..1) of each region, as the face analyser measured it.

    `balanced_by` is set by white_balance; an analyser leaves it None.
    `hair_source` says where the hair colour was read: the hair, or the
    eyebrows when no hair shows (bald, a hat, covered).
    """

    model_config = _MODEL

    skin: RGB
    hair: RGB
    iris: RGB
    image_mean: RGB
    paper: RGB | None = None
    balanced_by: Balance | None = None
    hair_source: HairSource = "hair"


class Lab(BaseModel):
    """A CIELAB colour against the D65 white."""

    model_config = _MODEL

    L: float = Field(ge=0.0, le=100.0, allow_inf_nan=False)
    a: float = Field(allow_inf_nan=False)
    b: float = Field(allow_inf_nan=False)

    @property
    def chroma(self) -> float:
        return math.hypot(self.a, self.b)

    @property
    def hue(self) -> float:
        """Hue angle in degrees, 0..360."""
        return math.degrees(math.atan2(self.b, self.a)) % 360.0


class ColourReadout(BaseModel):
    """What one selfie says: four plain readings and the numbers behind them.

    `hair_source` defaults to "hair" so readouts stored before it existed load.
    """

    model_config = _MODEL

    undertone: Undertone
    lightness: Lightness
    chroma: Chroma
    contrast: Contrast
    balanced_by: Balance
    skin: Lab
    hair: Lab
    iris: Lab
    hair_source: HairSource = "hair"

    @property
    def skin_hue(self) -> float:
        return self.skin.hue

    @property
    def depth(self) -> float:
        return _depth(self.skin, self.hair)

    @property
    def clarity(self) -> float:
        return _clarity(self.skin, self.iris)

    @property
    def spread(self) -> float:
        return _spread(self.skin, self.hair, self.iris)


class StudyAnswers(BaseModel):
    """The user's answers to the follow-up questions; "unsure" until asked."""

    model_config = _MODEL

    jewellery: Jewellery = "unsure"
    tan: Tan = "unsure"

    @property
    def score(self) -> int:
        """-2 (both say cool) .. +2 (both say warm)."""
        jewellery = {"gold": 1, "silver": -1}.get(self.jewellery, 0)
        tan = {"tans": 1, "burns": -1}.get(self.tan, 0)
        return jewellery + tan


class SeasonRule(NamedTuple):
    """One row of SEASON_RULES; None matches anything."""

    temperatures: frozenset[Temperature]
    lightness: Lightness | None
    chroma: Chroma | None
    contrast: Contrast | None
    season: Season


_WARM_SIDE: frozenset[Temperature] = frozenset({"warm", "warm-neutral"})
_COOL_SIDE: frozenset[Temperature] = frozenset({"cool", "cool-neutral"})
_WARM: frozenset[Temperature] = frozenset({"warm"})
_COOL: frozenset[Temperature] = frozenset({"cool"})
_WARM_NEUTRAL: frozenset[Temperature] = frozenset({"warm-neutral"})
_COOL_NEUTRAL: frozenset[Temperature] = frozenset({"cool-neutral"})

# (call) first match wins; the last block catches every remaining case
SEASON_RULES: tuple[SeasonRule, ...] = (
    # depth or lightness leads
    SeasonRule(_WARM_SIDE, "deep", None, None, Season.DEEP_AUTUMN),
    SeasonRule(_COOL_SIDE, "deep", None, None, Season.DEEP_WINTER),
    SeasonRule(_WARM_SIDE, "light", None, None, Season.LIGHT_SPRING),
    SeasonRule(_COOL_SIDE, "light", None, None, Season.LIGHT_SUMMER),
    # medium: clear and high contrast is bright, soft and low contrast is soft
    SeasonRule(_WARM_SIDE, "medium", "clear", "high", Season.BRIGHT_SPRING),
    SeasonRule(_COOL_SIDE, "medium", "clear", "high", Season.BRIGHT_WINTER),
    SeasonRule(_WARM_SIDE, "medium", "soft", "low", Season.SOFT_AUTUMN),
    SeasonRule(_COOL_SIDE, "medium", "soft", "low", Season.SOFT_SUMMER),
    # medium: a clear warm or cool undertone leads
    SeasonRule(_WARM, "medium", "clear", None, Season.WARM_SPRING),
    SeasonRule(_WARM, "medium", "soft", None, Season.WARM_AUTUMN),
    SeasonRule(_COOL, "medium", "clear", None, Season.COOL_WINTER),
    SeasonRule(_COOL, "medium", "soft", None, Season.COOL_SUMMER),
    # medium: a neutral lean goes bright or soft
    SeasonRule(_WARM_NEUTRAL, "medium", "clear", None, Season.BRIGHT_SPRING),
    SeasonRule(_COOL_NEUTRAL, "medium", "clear", None, Season.BRIGHT_WINTER),
    SeasonRule(_WARM_NEUTRAL, "medium", "soft", None, Season.SOFT_AUTUMN),
    SeasonRule(_COOL_NEUTRAL, "medium", "soft", None, Season.SOFT_SUMMER),
)


def _to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _to_srgb(c: float) -> float:
    c = min(1.0, max(0.0, c))
    encoded = 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
    return min(1.0, max(0.0, encoded))


def _checked(rgb: Sequence[float]) -> tuple[float, float, float]:
    if len(rgb) != 3:
        raise ValueError("an sRGB colour has three channels")
    if not all(math.isfinite(c) and 0.0 <= c <= 1.0 for c in rgb):
        raise ValueError("sRGB channels must be floats in 0..1")
    return (float(rgb[0]), float(rgb[1]), float(rgb[2]))


def srgb_to_lab(rgb: Sequence[float]) -> Lab:
    """sRGB (D65, 0..1) -> linear RGB -> XYZ -> CIELAB."""
    linear = [_to_linear(c) for c in _checked(rgb)]
    xyz = [sum(m * c for m, c in zip(row, linear, strict=True)) for row in _TO_XYZ]
    fx, fy, fz = (_f(v / white) for v, white in zip(xyz, _WHITE, strict=True))
    lightness = min(100.0, max(0.0, 116.0 * fy - 16.0))
    return Lab(L=lightness, a=500.0 * (fx - fy), b=200.0 * (fy - fz))


def _f(t: float) -> float:
    return t ** (1 / 3) if t > _EPSILON else t / (3 * (6 / 29) ** 2) + 4 / 29


def _is_white_paper(paper: RGB) -> bool:
    top, bottom = max(paper), min(paper)
    if top < PAPER_MIN_VALUE:
        return False
    return (top - bottom) / top <= PAPER_MAX_SATURATION


def white_balance(samples: RegionSamples) -> RegionSamples:
    """Balance every region against the paper, or gray-world without usable paper.

    Samples already balanced come back unchanged.
    """
    if samples.balanced_by is not None:
        return samples
    method: Balance
    if samples.paper is not None and _is_white_paper(samples.paper):
        gains = tuple(1.0 / _to_linear(c) for c in samples.paper)
        method = "paper"
    else:
        means = [_to_linear(c) for c in samples.image_mean]
        grey = sum(means) / 3
        low, high = GRAY_WORLD_GAINS
        gains = tuple(
            min(high, max(low, grey / m)) if m > 0 else high if grey > 0 else 1.0
            for m in means
        )
        method = "gray_world"

    def apply(rgb: RGB) -> RGB:
        r, g, b = (_to_srgb(_to_linear(c) * k) for c, k in zip(rgb, gains, strict=True))
        return (r, g, b)

    return RegionSamples(
        skin=apply(samples.skin),
        hair=apply(samples.hair),
        iris=apply(samples.iris),
        image_mean=apply(samples.image_mean),
        paper=None if samples.paper is None else apply(samples.paper),
        balanced_by=method,
        hair_source=samples.hair_source,
    )


def _depth(skin: Lab, hair: Lab) -> float:
    return (skin.L + hair.L) / 2


def _clarity(skin: Lab, iris: Lab) -> float:
    return (skin.chroma + iris.chroma) / 2


def _spread(skin: Lab, hair: Lab, iris: Lab) -> float:
    values = (skin.L, hair.L, iris.L)
    return max(values) - min(values)


def _undertone(hue: float) -> Undertone:
    if hue < COOL_BELOW_DEG:
        return "cool"
    if hue > WARM_ABOVE_DEG:
        return "warm"
    return "neutral"


def _lightness(depth: float) -> Lightness:
    if depth >= LIGHT_FROM:
        return "light"
    if depth < DEEP_BELOW:
        return "deep"
    return "medium"


def _contrast(spread: float) -> Contrast:
    if spread < LOW_CONTRAST_BELOW:
        return "low"
    if spread >= HIGH_CONTRAST_FROM:
        return "high"
    return "medium"


def measure(samples: RegionSamples) -> ColourReadout:
    """White-balance the samples (unless already balanced) and read them in CIELAB."""
    balanced = white_balance(samples)
    assert balanced.balanced_by is not None
    skin = srgb_to_lab(balanced.skin)
    hair = srgb_to_lab(balanced.hair)
    iris = srgb_to_lab(balanced.iris)
    return ColourReadout(
        undertone=_undertone(skin.hue),
        lightness=_lightness(_depth(skin, hair)),
        chroma="clear" if _clarity(skin, iris) >= CLEAR_FROM else "soft",
        contrast=_contrast(_spread(skin, hair, iris)),
        balanced_by=balanced.balanced_by,
        skin=skin,
        hair=hair,
        iris=iris,
        hair_source=balanced.hair_source,
    )


def temperature(readout: ColourReadout, answers: StudyAnswers) -> Temperature:
    """The undertone once the answers have had their say."""
    score = answers.score
    hue = readout.skin_hue
    if readout.undertone == "neutral":
        if score >= 2:
            return "warm"
        if score <= -2:
            return "cool"
        if score != 0:
            return "warm-neutral" if score > 0 else "cool-neutral"
        middle = (COOL_BELOW_DEG + WARM_ABOVE_DEG) / 2
        return "warm-neutral" if hue >= middle else "cool-neutral"
    if readout.undertone == "warm":
        borderline = hue <= WARM_ABOVE_DEG + BORDERLINE_DEG
        return "warm-neutral" if borderline and score <= -2 else "warm"
    borderline = hue >= COOL_BELOW_DEG - BORDERLINE_DEG
    return "cool-neutral" if borderline and score >= 2 else "cool"


def season_from(readout: ColourReadout, answers: StudyAnswers) -> Season:
    """The first rule in SEASON_RULES that fits the readout and answers."""
    temp = temperature(readout, answers)
    for rule in SEASON_RULES:
        if (
            temp in rule.temperatures
            and rule.lightness in (None, readout.lightness)
            and rule.chroma in (None, readout.chroma)
            and rule.contrast in (None, readout.contrast)
        ):
            return rule.season
    raise AssertionError("SEASON_RULES must cover every readout")  # pragma: no cover
