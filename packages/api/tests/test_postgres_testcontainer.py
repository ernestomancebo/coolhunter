"""When the suite starts its own throwaway Postgres: the decision, with no Docker."""

import pytest
from postgres_testcontainer import should_start_postgres

URL = "postgresql://u:p@localhost:5432/db"


def decide(env=None, docker_available=True, listing=False):
    return should_start_postgres(env or {}, docker_available, listing=listing)


def test_starts_by_default():
    assert decide() is True


def test_does_nothing_when_the_url_is_already_set():
    assert decide({"COOLHUNTER_TEST_DATABASE_URL": URL}) is False


def test_an_empty_url_counts_as_unset():
    assert decide({"COOLHUNTER_TEST_DATABASE_URL": ""}) is True


@pytest.mark.parametrize("value", ["0", "false", "no", "off"])
def test_opt_out(value):
    assert decide({"COOLHUNTER_TESTCONTAINERS": value}) is False


def test_other_values_do_not_opt_out():
    assert decide({"COOLHUNTER_TESTCONTAINERS": "1"}) is True


def test_does_nothing_without_docker():
    assert decide(docker_available=False) is False


def test_does_nothing_when_only_listing():
    assert decide(listing=True) is False
