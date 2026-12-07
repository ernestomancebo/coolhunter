import pytest
from coolhunter_api.domain.description import (
    MAX_DESCRIPTION_CHARS,
    Description,
    normalise,
    shorten,
)
from pydantic import ValidationError


def test_description_accepts_the_maximum_length():
    assert len(Description(text="a" * 200).text) == MAX_DESCRIPTION_CHARS


@pytest.mark.parametrize("text", ["a" * 201, "", "   "])
def test_description_rejects_invalid_text(text):
    with pytest.raises(ValidationError):
        Description(text=text)


def test_shorten_keeps_short_text_after_collapsing_whitespace():
    assert shorten("red   cotton\n shirt ", 50) == "red cotton shirt"


def test_shorten_never_cuts_mid_word():
    assert shorten("red cotton shirt", 10) == "red"


def test_shorten_hard_cuts_a_single_long_word():
    assert shorten("x" * 300, 200) == "x" * 200


def test_shorten_never_ends_in_punctuation_or_space():
    assert shorten("red, cotton shirt", 4) == "red"


NORMALISE_TABLE = [
    ("  Red  T-Shirt, Slim-Fit! ", "red t shirt slim fit"),
    ("ＲＥＤ　ｓｈｉｒｔ", "red shirt"),
    ("Café\tcrème", "café crème"),
    ("«Bag»", "bag"),
]


@pytest.mark.parametrize(("raw", "expected"), NORMALISE_TABLE)
def test_normalise_table(raw, expected):
    assert normalise(raw) == expected


@pytest.mark.parametrize("raw", [raw for raw, _ in NORMALISE_TABLE])
def test_normalise_is_idempotent(raw):
    assert normalise(normalise(raw)) == normalise(raw)


def test_shorten_cuts_a_long_structured_description_at_a_comma_free_word_boundary():
    text = "straight-leg jeans, light wash blue, high-waisted, stretch denim cotton"
    out = shorten(text, 60)
    assert len(out) <= 60
    assert out == "straight-leg jeans, light wash blue, high-waisted, stretch"


def test_shorten_keeps_a_structured_description_within_sixty():
    text = "bomber jacket, olive green, oversized, nylon"
    assert shorten(text, 60) == text
