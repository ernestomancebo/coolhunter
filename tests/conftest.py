"""Root test configuration: sibling test helpers import by module name, as they did under unittest discover."""

import sys
from pathlib import Path

import pytest
from coolhunter_core.testing import MeanColourEmbedder

HERE = str(Path(__file__).parent)
if HERE not in sys.path:
    sys.path.insert(0, HERE)


@pytest.fixture
def mean_colour_embedder():
    return MeanColourEmbedder()
