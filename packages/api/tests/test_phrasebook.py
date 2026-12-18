"""The phrasebook: reviewed wordings of the shopper's fixed lines, and their generator."""

import asyncio
import json
from datetime import UTC, datetime

import pytest

LAST = lambda options: options[-1]  # pick the last phrasing


def test_a_line_without_phrasings_is_said_as_written():
    from coolhunter_api.application.phrasebook import Phrasebook

    assert Phrasebook(pick=LAST).say("Hello.") == "Hello."


def test_a_line_is_said_as_written_or_in_one_of_its_phrasings():
    from coolhunter_api.application.phrasebook import Phrasebook

    seen = []
    book = Phrasebook(
        {"Hi.": ["Hey.", "Hello."]}, pick=lambda o: seen.append(o) or o[0]
    )

    assert book.say("Hi.") == "Hi."
    assert seen == [("Hi.", "Hey.", "Hello.")]


def test_a_phrase_names_the_required_words_a_wording_lacks():
    from coolhunter_api.application.phrasebook import Phrase

    phrase = Phrase("Gold or silver?", ("gold", "silver"))

    assert phrase.missing("GOLD or Silver, which one?") == ()
    assert phrase.missing("Which metal suits you?") == ("gold", "silver")


# --- the checked-in phrasings


def _all_phrases():
    from coolhunter_api.entrypoints.phrasings import ALL_PHRASES

    return ALL_PHRASES


def test_every_fixed_line_has_reviewed_phrasings():
    from coolhunter_api.application.phrasebook import Phrasebook

    book = Phrasebook.load()
    missing = [p.text for p in _all_phrases() if not book.phrasings(p.text)]
    assert missing == []


@pytest.mark.parametrize("phrase", _all_phrases(), ids=lambda p: p.text[:40])
def test_every_phrasing_keeps_the_required_words_and_length(phrase):
    from coolhunter_api.application.phrasebook import Phrasebook
    from coolhunter_api.entrypoints.phrasings import usable

    phrasings = Phrasebook.load().phrasings(phrase.text)
    assert usable(phrase, phrasings, len(phrasings)) == list(phrasings)


def test_the_phrasings_file_names_no_line_that_is_gone():
    from coolhunter_api.entrypoints.phrasings import OUTPUT

    known = {p.text for p in _all_phrases()}
    assert [line for line in json.loads(OUTPUT.read_text()) if line not in known] == []


def test_the_shopper_container_reads_the_checked_in_phrasings():
    from coolhunter_api.application.colour_study import ASK_TAN
    from coolhunter_api.container import ShopperContainer

    assert ShopperContainer().phrases().phrasings(ASK_TAN)


def test_phrasebook_has_finder_lines():
    from coolhunter_api.application.phrasebook import Phrasebook
    from coolhunter_api.entrypoints import shopper_graph as g

    lines = (g.FOUND, g.FOUND_FRESH, g.NONE_FOUND, g.ASK_COUNTRY, g.CATALOG_BUSY)
    known = {p.text: p for p in _all_phrases()}
    book = Phrasebook.load()
    for line in lines:
        assert line in known
        assert book.phrasings(line)
    assert "Which country should I search shops that ship to?" in g.ASK_COUNTRY
    assert "try again shortly" in g.CATALOG_BUSY
    # every wording of a line filled in code keeps its slots, so it fills the same
    for line in (g.FOUND, g.FOUND_FRESH, g.NONE_FOUND):
        for wording in (line, *book.phrasings(line)):
            assert known[line].missing(wording) == ()
            assert {"{count}", "{what}", "{country}"} & set(known[line].must_say)
    for wording in (g.FOUND_FRESH, *book.phrasings(g.FOUND_FRESH)):
        assert "moved on" in wording and "new" in wording
    for wording in (g.NONE_FOUND, *book.phrasings(g.NONE_FOUND)):
        assert "drop" in wording


def test_phrasebook_has_the_plain_none_found_line():
    from coolhunter_api.application.phrasebook import Phrasebook
    from coolhunter_api.entrypoints import shopper_graph as g

    known = {p.text: p for p in _all_phrases()}
    phrasings = Phrasebook.load().phrasings(g.NONE_FOUND_PLAIN)
    assert g.NONE_FOUND_PLAIN in known
    assert len(phrasings) == 3
    for wording in (g.NONE_FOUND_PLAIN, *phrasings):
        assert known[g.NONE_FOUND_PLAIN].missing(wording) == ()
        assert "{what}" in wording and "{country}" in wording
        assert "{applied}" not in wording and "drop" not in wording


# --- the lines said through a phrasebook


def test_the_colour_study_says_its_questions_through_the_phrasebook():
    from coolhunter_api.application.colour_study import ASK_SELFIE, ColourStudyFlow
    from coolhunter_api.application.phrasebook import Phrasebook
    from coolhunter_api.testing import (
        FakeClock,
        FakeFaceAnalyser,
        FakeSelfieInbox,
        InMemoryColourStudyStore,
        InMemoryProfileStore,
        ScriptedClassifier,
    )

    flow = ColourStudyFlow(
        InMemoryColourStudyStore(),
        InMemoryProfileStore(),
        FakeSelfieInbox(),
        FakeFaceAnalyser(),
        FakeClock(datetime(2026, 12, 1, tzinfo=UTC)),
        ScriptedClassifier(),
        phrases=Phrasebook({ASK_SELFIE: ["Send a selfie, please."]}, pick=LAST),
    )

    assert asyncio.run(flow.start("user-1")).text == "Send a selfie, please."


# --- the generator


def _writer(answers):
    calls = []

    async def write(phrase, count):
        calls.append((phrase.text, count))
        return answers.get(phrase.text, [])

    return write, calls


def test_refresh_keeps_reviewed_phrasings_and_writes_only_missing_lines():
    from coolhunter_api.application.phrasebook import Phrase
    from coolhunter_api.entrypoints.phrasings import refresh

    tan = Phrase("Tan or burn?", ("tan", "burn"))
    gold = Phrase("Gold or silver?", ("gold", "silver"))
    write, calls = _writer({gold.text: ["Silver or gold, then?"]})
    current = {tan.text: ["Do you tan or burn?"], "A line that is gone.": ["x"]}

    out = asyncio.run(refresh(current, [tan, gold], write, count=3))

    assert out == {
        gold.text: ["Silver or gold, then?"],
        tan.text: ["Do you tan or burn?"],
    }
    assert calls == [(gold.text, 3)]


def test_refresh_drops_wordings_that_lose_a_required_word_or_run_long():
    from coolhunter_api.application.phrasebook import Phrase
    from coolhunter_api.entrypoints.phrasings import refresh

    tan = Phrase("Tan or burn?", ("tan", "burn"))
    written = [
        "Tan or burn?",  # the line itself
        "Do you burn?",  # lost "tan"
        "Do you tan or burn?",
        "Do you  tan or burn?",  # the same once spaces are tidied
        "Do you tan or burn " + "really " * 10 + "?",  # too long
    ]
    write, _ = _writer({tan.text: written})

    assert asyncio.run(refresh({}, [tan], write)) == {tan.text: ["Do you tan or burn?"]}


def test_refresh_everything_writes_every_line_again():
    from coolhunter_api.application.phrasebook import Phrase
    from coolhunter_api.entrypoints.phrasings import refresh

    tan = Phrase("Tan or burn?", ("tan", "burn"))
    write, calls = _writer({tan.text: ["Tan, or burn?"]})

    out = asyncio.run(
        refresh({tan.text: ["Do you tan or burn?"]}, [tan], write, everything=True)
    )

    assert out == {tan.text: ["Tan, or burn?"]}
    assert calls == [(tan.text, 5)]


def test_phrasebook_has_the_exhausted_and_ask_what_lines():
    from coolhunter_api.application.phrasebook import Phrasebook
    from coolhunter_api.entrypoints import shopper_graph as g

    known = {p.text: p for p in _all_phrases()}
    book = Phrasebook.load()
    assert g.EXHAUSTED == (
        "That's everything I found for {what}. Want me to try different words?"
    )
    assert g.ASK_WHAT == (
        "What are you looking for? A garment, a colour or a style is enough."
    )
    for line in (g.EXHAUSTED, g.ASK_WHAT):
        phrasings = book.phrasings(line)
        assert line in known
        assert len(phrasings) == 3
        for wording in (line, *phrasings):
            assert known[line].missing(wording) == ()
    for wording in (g.EXHAUSTED, *book.phrasings(g.EXHAUSTED)):
        assert "{what}" in wording and "{country}" not in wording
