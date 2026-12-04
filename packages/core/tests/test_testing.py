"""The Faker-backed fakes in coolhunter_core.testing: seeded, shaped like the real thing, Faker only when called."""

import subprocess
import sys

from coolhunter_core.catalog import ARTICLE_TYPE_TO_CLASS
from coolhunter_core.testing import fake_catalog_rows, fake_person
from faker import Faker


def test_rows_are_deterministic_for_a_seed():
    first, second = Faker(), Faker()
    first.seed_instance(7)
    second.seed_instance(7)
    assert fake_catalog_rows(first, 12) == fake_catalog_rows(second, 12)


def test_rows_are_unique_and_match_the_class_mapping(fake):
    rows = fake_catalog_rows(fake, 40)
    assert len(rows) == 40
    assert len({row["id"] for row in rows}) == 40
    for row in rows:
        assert set(row) == {
            "id",
            "path",
            "article_type",
            "our_class",
            "colour",
            "gender",
        }
        assert ARTICLE_TYPE_TO_CLASS[row["article_type"]] == row["our_class"]
        assert row["our_class"] is not None
    only_tops = fake_catalog_rows(fake, 15, classes=["top"])
    assert {row["our_class"] for row in only_tops} == {"top"}


def test_person_box_inside_image(fake):
    for _ in range(50):
        person = fake_person(fake, 200, 300)
        x1, y1, x2, y2 = person["box"]
        assert 0 <= x1 < x2 <= 200
        assert 0 <= y1 < y2 <= 300
        assert 0 < person["conf"] <= 1


def test_testing_imports_without_faker():
    code = (
        "import sys; sys.modules['faker'] = None; "
        "import coolhunter_core, coolhunter_core.testing"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], check=False, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
