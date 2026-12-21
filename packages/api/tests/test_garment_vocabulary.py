import pytest
from coolhunter_api.domain.garment_vocabulary import ClothingKey, normalize_value
from pydantic import ValidationError


def test_a_quiz_label_or_slug_is_the_same_characteristic():
    assert normalize_value("material", "Silk and satin") == "silk-satin"
    assert normalize_value("material", "silk-satin") == "silk-satin"
    assert normalize_value("colour", "  Black   and Dark Tones ") == "black-and-dark"


def test_anything_else_stays_free_text_casefolded_and_trimmed():
    assert normalize_value("material", "  Corduroy ") == "corduroy"


def test_a_key_is_its_category_and_normalized_value():
    assert ClothingKey(category="material", value="Leather").identity == (
        "material",
        "leather",
    )


def test_a_key_needs_a_known_category_and_a_value():
    with pytest.raises(ValidationError):
        ClothingKey(category="brand", value="Acme")
    with pytest.raises(ValidationError):
        ClothingKey(category="material", value="   ")
