"""Core test fixtures: a seeded Faker, the mean-colour embedder and a swatch catalog."""

import pytest
from coolhunter_core.testing import MeanColourEmbedder, swatch_rows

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
