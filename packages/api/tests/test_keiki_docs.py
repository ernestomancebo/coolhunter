import re
from pathlib import Path

from coolhunter_api.platform.settings import Settings

DOC = Path(__file__).resolve().parents[3] / "docs" / "keiki-setup.md"
NOT_A_SETTING = {"COOLHUNTER_KEIKI_API_KEY"}


def test_every_keiki_name_in_the_guide_is_a_settings_field():
    names = (
        set(re.findall(r"COOLHUNTER_KEIKI_[A-Z_]+", DOC.read_text())) - NOT_A_SETTING
    )
    assert names
    for name in names:
        field = name.removeprefix("COOLHUNTER_").lower()
        assert field in Settings.model_fields, name


def test_guide_does_not_use_the_misspelt_serpapi_name():
    assert "SERAPI_API_KEY" not in DOC.read_text()
