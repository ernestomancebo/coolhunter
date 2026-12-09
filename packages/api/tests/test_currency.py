import pytest
from coolhunter_api.application.currency import (
    currencies_in,
    mentions_currency,
    named_currency,
    stated_currency,
)


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("USD", "USD"),
        ("usd", "USD"),
        ("US dollars", "USD"),
        ("in american dollars", "USD"),
        ("US$", "USD"),
        ("cad", "CAD"),
        ("CAD please", "CAD"),
        ("canadian dollars", "CAD"),
        ("Canadian", "CAD"),
        ("C$", "CAD"),
        ("EUR", "EUR"),
        ("euros", "EUR"),
        ("euro", "EUR"),
        ("€", "EUR"),
        ("under 80€", "EUR"),
        ("GBP", "GBP"),
        ("pounds", "GBP"),
        ("£", "GBP"),
        ("MXN", "MXN"),
        ("mexican pesos", "MXN"),
        ("CHF", "CHF"),
        ("it's in SEK", "SEK"),
        ("sek", "SEK"),
        ("yen", "JPY"),
    ],
)
def test_a_named_currency_is_read_as_its_iso_code(text, code):
    assert named_currency(text) == code
    assert mentions_currency(text)


@pytest.mark.parametrize("text", ["$", "$80", "dollars", "80 bucks", "pesos"])
def test_a_bare_dollar_or_peso_is_ambiguous(text):
    assert named_currency(text) is None
    assert mentions_currency(text)


@pytest.mark.parametrize(
    "text",
    ["yes", "under 80", "the top one", "gold", "I tan", "all of them", "try it"],
)
def test_ordinary_words_name_no_currency(text):
    assert named_currency(text) is None
    assert not mentions_currency(text)


def test_an_iso_code_that_is_also_a_word_counts_in_capitals_or_alone():
    assert named_currency("TOP") == "TOP"
    assert named_currency("top") == "TOP"
    assert named_currency("the top one") is None


def test_two_different_currencies_are_ambiguous():
    assert currencies_in("USD or CAD") == frozenset({"USD", "CAD"})
    assert named_currency("USD or CAD") is None
    assert mentions_currency("USD or CAD")


def test_the_same_currency_twice_is_one():
    assert named_currency("80 euros, EUR") == "EUR"


def test_a_proposed_currency_stands_only_if_the_text_names_it():
    assert stated_currency("under 80 cad", "cad") == "CAD"
    assert stated_currency("under 80", "USD") is None
    assert stated_currency("under $80", "USD") is None
    assert stated_currency("under 80 euros", None) == "EUR"
    assert stated_currency("under 80 euros", "USD") == "EUR"
    assert stated_currency("80 CAD, not USD", "USD") == "USD"
    assert stated_currency("80 CAD, not USD", None) is None
