"""Root test configuration: sibling test helpers import by module name, as they did under unittest discover."""

import sys
from pathlib import Path

import pytest
from coolhunter_core.testing import MeanColourEmbedder, swatch_rows

HERE = str(Path(__file__).parent)
if HERE not in sys.path:
    sys.path.insert(0, HERE)


SWATCHES = [
    (1, (200, 0, 0), "Tshirts", "top", "red"),
    (2, (0, 0, 200), "Tshirts", "top", "blue"),
    (3, (0, 200, 0), "Jeans", "pants", "green"),
]


@pytest.fixture
def fake():
    from faker import Faker

    instance = Faker()
    instance.seed_instance(0)
    return instance


@pytest.fixture
def mean_colour_embedder():
    return MeanColourEmbedder()


@pytest.fixture
def swatch_catalog(tmp_path):
    return swatch_rows(tmp_path, SWATCHES)
