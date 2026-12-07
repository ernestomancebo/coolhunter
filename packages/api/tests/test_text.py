import time

import pytest
from coolhunter_api.platform.text import drop_amounts, drop_urls


def test_drop_urls_removes_links_and_keeps_the_words():
    text = "See https://shop.example/a and www.shop.example now, (http://x.y)."
    assert drop_urls(text) == "See and now,"


@pytest.mark.parametrize(
    "text",
    [
        "Go to evil.com/deal now",
        "Go to evil.com now",
        "Go to EVIL.COM. now",
        "Go to [here](evil.com) now",
        "Go to [this shop](evil.com) now",
        "Go to [here](https://evil.com) now",
        "Go to <evil.co.uk/a?b=c> now",
        "Go to sub-domain.evil.io/x/y now",
    ],
)
def test_drop_urls_removes_bare_domains_and_markdown_links(text):
    assert drop_urls(text) == "Go to now"


def test_drop_urls_keeps_lines_and_plain_words():
    text = "Best pick: the linen shirt\n\nAsk me   about bands"
    assert drop_urls(text) == "Best pick: the linen shirt\n\nAsk me about bands"


def test_drop_urls_handles_empty_text():
    assert drop_urls("") == ""
    assert drop_urls("   ") == ""


@pytest.mark.parametrize(
    "text",
    [
        "It costs $12.99 today",
        "It costs US$12 today",
        "It costs 12.99 USD today",
        "It costs usd 12 today",
        "It costs €40 today",
        "It costs 40 EUR today",
        "It costs 40€ today",
        "It costs £1,200 today",
        "It costs 40 dollars today",
        "It costs 40 bucks today",
    ],
)
def test_drop_amounts_removes_money(text):
    assert drop_amounts(text) == "It costs today"


def test_drop_amounts_keeps_other_numbers_and_lines():
    text = "Band 2 fits\n3 picks for 2 garments"
    assert drop_amounts(text) == text


def test_the_scrubbers_are_fast_on_hostile_input():
    hostile = (
        " " * 50_000
        + "1" * 50_000
        + "a." * 20_000
        + "$" * 20_000
        + "[" * 20_000
        + "](" * 20_000
    )
    start = time.perf_counter()
    drop_urls(hostile)
    drop_amounts(hostile)
    assert time.perf_counter() - start < 1
