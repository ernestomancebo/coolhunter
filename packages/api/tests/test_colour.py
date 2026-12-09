import itertools
import math

import pytest
from coolhunter_api.domain.colour import (
    COOL_BELOW_DEG,
    SEASON_RULES,
    WARM_ABOVE_DEG,
    ColourReadout,
    Lab,
    RegionSamples,
    StudyAnswers,
    measure,
    season_from,
    srgb_to_lab,
    temperature,
    white_balance,
)
from coolhunter_api.domain.profile import Season
from pydantic import ValidationError

GREY = (0.5, 0.5, 0.5)


def _samples(**overrides):
    values = {
        "skin": (0.87, 0.70, 0.58),
        "hair": (0.25, 0.17, 0.12),
        "iris": (0.35, 0.28, 0.20),
        "paper": (0.95, 0.95, 0.95),
        "image_mean": GREY,
    }
    return RegionSamples(**(values | overrides))


def _skin(hue, chroma=20.0, lightness=60.0):
    rad = math.radians(hue)
    return Lab(L=lightness, a=chroma * math.cos(rad), b=chroma * math.sin(rad))


def _readout(undertone, lightness, chroma, contrast, hue=None):
    if hue is None:
        hue = {"warm": 65.0, "neutral": 54.0, "cool": 42.0}[undertone]
    return ColourReadout(
        undertone=undertone,
        lightness=lightness,
        chroma=chroma,
        contrast=contrast,
        balanced_by="paper",
        skin=_skin(hue),
        hair=Lab(L=30, a=5, b=10),
        iris=Lab(L=40, a=3, b=8),
    )


def _close(got, want, tol=1e-6):
    assert all(abs(g - w) <= tol for g, w in zip(got, want, strict=True)), got


# --- sRGB to CIELAB ---


@pytest.mark.parametrize(
    ("rgb", "lab"),
    [
        ((1.0, 1.0, 1.0), (100.0, 0.0, 0.0)),
        ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0)),
        ((1.0, 0.0, 0.0), (53.24, 80.09, 67.20)),
        ((0.0, 1.0, 0.0), (87.73, -86.18, 83.18)),
        ((0.0, 0.0, 1.0), (32.30, 79.19, -107.86)),
        ((0.5, 0.5, 0.5), (53.39, 0.0, 0.0)),
    ],
)
def test_srgb_to_lab_matches_reference_values(rgb, lab):
    got = srgb_to_lab(rgb)
    _close((got.L, got.a, got.b), lab, tol=0.05)


def test_lab_chroma_and_hue():
    lab = Lab(L=50, a=10, b=10)
    assert lab.chroma == pytest.approx(math.hypot(10, 10))
    assert lab.hue == pytest.approx(45.0)
    assert Lab(L=50, a=0, b=-10).hue == pytest.approx(270.0)


@pytest.mark.parametrize(
    "rgb",
    [(255, 0, 0), (-0.1, 0.0, 0.0), (0.5, 0.5), (math.nan, 0.0, 0.0), (0.5,) * 4],
)
def test_srgb_to_lab_rejects_invalid_colours(rgb):
    with pytest.raises(ValueError):
        srgb_to_lab(rgb)


# --- RegionSamples ---


@pytest.mark.parametrize(
    "overrides",
    [
        {"skin": (255, 200, 180)},
        {"hair": (-0.01, 0.1, 0.1)},
        {"iris": (0.2, 0.2)},
        {"paper": (math.nan, 1.0, 1.0)},
        {"image_mean": (math.inf, 0.5, 0.5)},
        {"skin": None},
        {"unknown": GREY},
    ],
)
def test_region_samples_rejects_invalid_values(overrides):
    with pytest.raises(ValidationError):
        _samples(**overrides)


def test_region_samples_needs_skin_hair_iris_and_image_mean():
    with pytest.raises(ValidationError):
        RegionSamples(skin=GREY, hair=GREY, image_mean=GREY)
    samples = RegionSamples(skin=GREY, hair=GREY, iris=GREY, image_mean=GREY)
    assert samples.paper is None
    assert samples.balanced_by is None
    assert samples.hair_source == "hair"


def test_region_samples_name_where_the_hair_colour_came_from():
    assert _samples(hair_source="eyebrows").hair_source == "eyebrows"
    with pytest.raises(ValidationError):
        _samples(hair_source="beard")


def test_white_balance_keeps_the_hair_source():
    assert white_balance(_samples(hair_source="eyebrows")).hair_source == "eyebrows"


def test_region_samples_are_frozen():
    with pytest.raises(ValidationError):
        _samples().skin = GREY


# --- white balance ---


def test_paper_white_balance_neutralises_a_tinted_paper():
    tint = (0.95, 0.85, 0.70)
    out = white_balance(_samples(paper=tint, skin=tint, image_mean=(0.6, 0.5, 0.4)))
    assert out.balanced_by == "paper"
    _close(out.paper, (1.0, 1.0, 1.0))
    # a region the same colour as the paper becomes white too
    _close(out.skin, (1.0, 1.0, 1.0))


def test_paper_white_balance_keeps_ratios_against_the_paper():
    paper = (0.8, 0.8, 0.8)
    out = white_balance(_samples(paper=paper, skin=(0.4, 0.4, 0.4)))
    # skin half as bright as the paper in linear light stays half of white
    assert out.skin[0] == pytest.approx(out.skin[1])
    assert srgb_to_lab(out.skin).a == pytest.approx(0.0, abs=1e-3)
    assert srgb_to_lab(out.skin).L < 100


def test_paper_white_balance_clips_brighter_than_paper_to_white():
    out = white_balance(_samples(paper=(0.7, 0.7, 0.7), skin=(0.9, 0.9, 0.9)))
    assert out.balanced_by == "paper"
    _close(out.skin, (1.0, 1.0, 1.0))


@pytest.mark.parametrize(
    "paper",
    [
        None,
        (0.2, 0.2, 0.2),  # too dark
        (0.9, 0.3, 0.3),  # coloured, not white paper
        (0.2, 0.9, 0.9),  # coloured, not white paper
    ],
)
def test_gray_world_when_paper_is_missing_dark_or_coloured(paper):
    out = white_balance(_samples(paper=paper, image_mean=(0.6, 0.5, 0.4)))
    assert out.balanced_by == "gray_world"
    r, g, b = out.image_mean
    assert r == pytest.approx(g)
    assert g == pytest.approx(b)


def test_gray_world_gains_are_bounded():
    # a nearly pure red image cannot blow blue up without limit
    out = white_balance(_samples(paper=None, image_mean=(0.8, 0.05, 0.0)))
    assert out.balanced_by == "gray_world"
    assert all(0.0 <= c <= 1.0 for c in out.skin)


def test_white_balance_is_idempotent():
    once = white_balance(_samples(paper=(0.95, 0.85, 0.70)))
    assert white_balance(once) == once


# --- measure ---


def test_measure_balances_and_keeps_the_raw_numbers():
    samples = _samples()
    readout = measure(samples)
    balanced = white_balance(samples)
    assert readout.balanced_by == "paper"
    assert readout.skin == srgb_to_lab(balanced.skin)
    assert readout.hair == srgb_to_lab(balanced.hair)
    assert readout.iris == srgb_to_lab(balanced.iris)
    assert readout.skin_hue == pytest.approx(readout.skin.hue)


def test_measure_carries_the_hair_source_into_the_readout():
    assert measure(_samples()).hair_source == "hair"
    assert measure(_samples(hair_source="eyebrows")).hair_source == "eyebrows"


def test_measure_reports_gray_world_when_there_is_no_paper():
    assert measure(_samples(paper=None)).balanced_by == "gray_world"


def test_measure_reads_the_undertone_from_the_skin_hue():
    neutral_paper = {"paper": (1.0, 1.0, 1.0)}
    warm = measure(_samples(skin=(0.85, 0.70, 0.50), **neutral_paper))
    cool = measure(_samples(skin=(0.85, 0.66, 0.66), **neutral_paper))
    assert warm.skin_hue > WARM_ABOVE_DEG
    assert warm.undertone == "warm"
    assert cool.skin_hue < COOL_BELOW_DEG
    assert cool.undertone == "cool"


def test_measure_reads_lightness_chroma_and_contrast():
    light = measure(
        _samples(
            skin=(0.95, 0.85, 0.78),
            hair=(0.85, 0.75, 0.55),
            iris=(0.55, 0.65, 0.75),
            paper=(1.0, 1.0, 1.0),
        )
    )
    deep = measure(
        _samples(
            skin=(0.40, 0.27, 0.20),
            hair=(0.05, 0.04, 0.04),
            iris=(0.12, 0.08, 0.06),
            paper=(1.0, 1.0, 1.0),
        )
    )
    assert light.lightness == "light"
    assert light.contrast == "low"
    assert deep.lightness == "deep"
    contrasty = measure(
        _samples(
            skin=(0.95, 0.82, 0.78),
            hair=(0.05, 0.04, 0.04),
            iris=(0.15, 0.30, 0.55),
            paper=(1.0, 1.0, 1.0),
        )
    )
    assert contrasty.contrast == "high"
    assert contrasty.spread > light.spread
    vivid = measure(
        _samples(
            skin=(0.95, 0.65, 0.45),
            iris=(0.10, 0.45, 0.80),
            paper=(1.0, 1.0, 1.0),
        )
    )
    muted = measure(
        _samples(
            skin=(0.70, 0.64, 0.60),
            iris=(0.45, 0.45, 0.42),
            paper=(1.0, 1.0, 1.0),
        )
    )
    assert vivid.chroma == "clear"
    assert muted.chroma == "soft"


def test_same_samples_give_the_same_readout_and_season():
    answers = StudyAnswers(jewellery="gold", tan="tans")
    assert measure(_samples()) == measure(_samples())
    assert season_from(measure(_samples()), answers) == season_from(
        measure(_samples()), answers
    )


def test_readout_survives_a_round_trip_through_json():
    readout = measure(_samples())
    assert ColourReadout.model_validate_json(readout.model_dump_json()) == readout
    brows = measure(_samples(hair_source="eyebrows"))
    assert ColourReadout.model_validate_json(brows.model_dump_json()) == brows


def test_a_readout_stored_before_hair_source_existed_still_loads():
    stored = measure(_samples()).model_dump(mode="json")
    del stored["hair_source"]
    assert ColourReadout.model_validate(stored).hair_source == "hair"


# --- season rules ---

UNSURE = StudyAnswers()


@pytest.mark.parametrize(
    ("undertone", "lightness", "chroma", "contrast", "season"),
    [
        ("warm", "light", "clear", "medium", Season.LIGHT_SPRING),
        ("warm", "medium", "clear", "medium", Season.WARM_SPRING),
        ("warm", "medium", "clear", "high", Season.BRIGHT_SPRING),
        ("cool", "light", "soft", "low", Season.LIGHT_SUMMER),
        ("cool", "medium", "soft", "high", Season.COOL_SUMMER),
        ("cool", "medium", "soft", "low", Season.SOFT_SUMMER),
        ("warm", "medium", "soft", "low", Season.SOFT_AUTUMN),
        ("warm", "medium", "soft", "medium", Season.WARM_AUTUMN),
        ("warm", "deep", "soft", "high", Season.DEEP_AUTUMN),
        ("cool", "deep", "clear", "high", Season.DEEP_WINTER),
        ("cool", "medium", "clear", "medium", Season.COOL_WINTER),
        ("cool", "medium", "clear", "high", Season.BRIGHT_WINTER),
    ],
)
def test_each_season_is_reachable(undertone, lightness, chroma, contrast, season):
    readout = _readout(undertone, lightness, chroma, contrast)
    assert season_from(readout, UNSURE) == season


def test_the_rule_table_names_all_twelve_seasons():
    assert {rule.season for rule in SEASON_RULES} == set(Season)


def test_every_readout_and_answer_gives_a_season():
    answers = [
        StudyAnswers(jewellery=j, tan=t)
        for j in ("gold", "silver", "both", "unsure")
        for t in ("tans", "burns", "both", "unsure")
    ]
    for undertone, hue in (
        ("warm", 59.0),
        ("warm", 70.0),
        ("neutral", 52.0),
        ("neutral", 56.0),
        ("cool", 49.0),
        ("cool", 40.0),
    ):
        for lightness, chroma, contrast in itertools.product(
            ("light", "medium", "deep"), ("soft", "clear"), ("low", "medium", "high")
        ):
            readout = _readout(undertone, lightness, chroma, contrast, hue=hue)
            for a in answers:
                assert season_from(readout, a) in set(Season)


@pytest.mark.parametrize(
    ("answers", "expected_temperature", "season"),
    [
        (StudyAnswers(), "cool-neutral", Season.SOFT_SUMMER),
        (StudyAnswers(jewellery="gold"), "warm-neutral", Season.SOFT_AUTUMN),
        (StudyAnswers(jewellery="gold", tan="tans"), "warm", Season.WARM_AUTUMN),
        (StudyAnswers(jewellery="silver", tan="burns"), "cool", Season.COOL_SUMMER),
        (
            StudyAnswers(jewellery="both", tan="both"),
            "cool-neutral",
            Season.SOFT_SUMMER,
        ),
        (
            StudyAnswers(jewellery="gold", tan="burns"),
            "cool-neutral",
            Season.SOFT_SUMMER,
        ),
    ],
)
def test_answers_settle_a_neutral_undertone(answers, expected_temperature, season):
    # hue 53 leans cool inside the neutral band
    readout = _readout("neutral", "medium", "soft", "medium", hue=53.0)
    assert temperature(readout, answers) == expected_temperature
    assert season_from(readout, answers) == season


def test_neutral_with_no_answers_leans_by_the_skin_hue():
    warm_lean = _readout("neutral", "medium", "clear", "medium", hue=56.0)
    cool_lean = _readout("neutral", "medium", "clear", "medium", hue=52.0)
    assert season_from(warm_lean, UNSURE) == Season.BRIGHT_SPRING
    assert season_from(cool_lean, UNSURE) == Season.BRIGHT_WINTER


def test_answers_against_a_borderline_undertone_soften_it():
    against = StudyAnswers(jewellery="silver", tan="burns")
    borderline = _readout("warm", "medium", "clear", "medium", hue=59.5)
    clear_warm = _readout("warm", "medium", "clear", "medium", hue=70.0)
    assert temperature(borderline, against) == "warm-neutral"
    assert season_from(borderline, against) == Season.BRIGHT_SPRING
    assert season_from(borderline, UNSURE) == Season.WARM_SPRING
    assert temperature(clear_warm, against) == "warm"
    assert season_from(clear_warm, against) == Season.WARM_SPRING

    cool_borderline = _readout("cool", "medium", "soft", "medium", hue=48.5)
    for_warm = StudyAnswers(jewellery="gold", tan="tans")
    assert temperature(cool_borderline, for_warm) == "cool-neutral"
    assert season_from(cool_borderline, for_warm) == Season.SOFT_SUMMER


def test_one_answer_does_not_move_a_borderline_undertone():
    borderline = _readout("warm", "medium", "clear", "medium", hue=59.5)
    assert temperature(borderline, StudyAnswers(jewellery="silver")) == "warm"


@pytest.mark.parametrize(
    "answers",
    [{"jewellery": "platinum"}, {"tan": "freckles"}, {"mood": "happy"}],
)
def test_study_answers_reject_unknown_values(answers):
    with pytest.raises(ValidationError):
        StudyAnswers(**answers)


def test_readout_rejects_unknown_categories():
    with pytest.raises(ValidationError):
        _readout("lukewarm", "medium", "soft", "low", hue=54.0)
    with pytest.raises(ValidationError):
        Lab(L=120, a=0, b=0)
