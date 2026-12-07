"""API test fixtures: a seeded Faker and an environment with no COOLHUNTER_* variables."""

import os

import pytest


@pytest.fixture
def fake():
    from faker import Faker

    instance = Faker()
    instance.seed_instance(0)
    return instance


@pytest.fixture
def clean_env(monkeypatch):
    for name in list(os.environ):
        if name.startswith("COOLHUNTER_"):
            monkeypatch.delenv(name)
    return monkeypatch
