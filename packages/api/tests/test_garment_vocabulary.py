from coolhunter_api.domain.garment_vocabulary import normalize_value


def test_a_quiz_label_or_slug_is_the_same_characteristic():
    assert normalize_value("material", "Silk and satin") == "silk-satin"
    assert normalize_value("material", "silk-satin") == "silk-satin"
    assert normalize_value("colour", "  Black   and Dark Tones ") == "black-and-dark"


def test_anything_else_stays_free_text_casefolded_and_trimmed():
    assert normalize_value("material", "  Corduroy ") == "corduroy"
