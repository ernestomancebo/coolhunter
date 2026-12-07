"""The api package exposes its five layers as importable subpackages."""

import importlib


def test_layers_import():
    package = importlib.import_module("coolhunter_api")
    assert package.__name__ == "coolhunter_api"
    for layer in ("domain", "application", "infrastructure", "entrypoints", "platform"):
        module = importlib.import_module(f"coolhunter_api.{layer}")
        assert module.__name__ == f"coolhunter_api.{layer}"
