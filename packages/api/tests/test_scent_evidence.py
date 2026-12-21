"""The evidence gate for scents a shopper states in the chat (ADR 0020's rule)."""

import typing

import pytest
from coolhunter_api.application.scent_evidence import (
    Refused,
    ScentClass,
    ScentInput,
    StatedScents,
    check_stated_scents,
    is_a_note,
    speaks_of_someone_else,
)
from coolhunter_api.domain.fragrance_quiz import SCENT_CLASSES
from coolhunter_api.domain.profile import ScentNote
from pydantic import ValidationError

MESSAGE = "I love vanilla and hate patchouli"


def scent(note, scent_class=None):
    return ScentInput(note=note, scent_class=scent_class)


def check(
    liked=(),
    avoided=(),
    evidence=MESSAGE,
    message=MESSAGE,
    *,
    for_someone_else=False,
    quiz_on_file=False,
):
    return check_stated_scents(
        list(liked),
        list(avoided),
        evidence,
        message,
        for_someone_else=for_someone_else,
        quiz_on_file=quiz_on_file,
    )


def test_the_class_literal_is_the_quiz_s_eleven_ids():
    assert typing.get_args(ScentClass) == SCENT_CLASSES
    assert len(SCENT_CLASSES) == 11


def test_stated_notes_supported_by_the_quote_are_kept_with_their_table_class():
    stated = check([scent("Vanilla")], [scent("patchouli")])
    assert stated == StatedScents(
        liked=(ScentNote(note="vanilla", scent_class="sweet"),),
        avoided=(ScentNote(note="patchouli", scent_class="moss"),),
    )


def test_the_quote_must_be_in_the_latest_message():
    refused = check([scent("vanilla")], evidence="I adore vanilla")
    assert refused == Refused("unsupported", liked=(0,))


def test_a_note_not_in_the_quote_is_unsupported_by_its_index_only():
    refused = check(
        [scent("vanilla"), scent("rose")],
        [scent("patchouli")],
        evidence="I love vanilla",
    )
    assert refused == Refused("unsupported", liked=(1,), avoided=(0,))


def test_a_quote_over_200_characters_supports_nothing():
    message = "I love vanilla " + "and so on " * 30
    refused = check([scent("vanilla")], evidence=message, message=message)
    assert refused == Refused("unsupported", liked=(0,))


def test_an_empty_quote_supports_nothing():
    assert check([scent("vanilla")], evidence="  ") == Refused(
        "unsupported", liked=(0,)
    )


def test_a_quote_copied_with_its_full_stop_and_other_case_still_counts():
    stated = check(
        [scent("vanilla")], evidence="i LOVE vanilla.", message="I love vanilla."
    )
    assert isinstance(stated, StatedScents)


def test_a_note_is_a_whole_word_of_the_quote():
    refused = check([scent("van")], evidence="I love vanilla")
    assert refused == Refused("unsupported", liked=(0,))


def test_someone_else_is_refused_whatever_the_quote():
    assert check([scent("vanilla")], for_someone_else=True) == Refused(
        "for_someone_else"
    )


@pytest.mark.parametrize(
    "message",
    [
        "my sister loves oud",
        "My boyfriend hates oud",
        "she loves oud",
        "it's a gift, she likes oud",
        "for my mum, she likes oud",
    ],
)
def test_a_message_about_someone_else_is_unclear(message):
    assert speaks_of_someone_else(message)
    refused = check([scent("oud")], evidence="oud", message=message)
    assert refused == Refused("whose_unclear")


@pytest.mark.parametrize(
    "message",
    ["I love vanilla and hate patchouli", "I hate them when they're too sweet"],
)
def test_a_message_about_oneself_is_not_about_someone_else(message):
    assert not speaks_of_someone_else(message)


def test_a_quiz_on_file_refuses_the_save():
    assert check([scent("vanilla")], quiz_on_file=True) == Refused("quiz_on_file")


def test_more_than_eight_in_a_list_is_too_many():
    notes = [scent(f"note{i}") for i in range(9)]
    assert check(notes) == Refused("too_many")
    assert check(avoided=notes) == Refused("too_many")


def test_a_note_in_both_lists_is_a_conflict_by_index():
    refused = check([scent("vanilla")], [scent("Vanilla ")])
    assert refused == Refused("conflict", liked=(0,), avoided=(0,))


def test_nothing_given_is_nothing_to_save():
    assert check() == Refused("nothing_to_save")


def test_a_repeated_note_is_kept_once():
    stated = check([scent("vanilla"), scent("VANILLA")])
    assert isinstance(stated, StatedScents)
    assert [n.note for n in stated.liked] == ["vanilla"]


def test_notes_are_normalised():
    stated = check(
        [scent("  Néroli  ")], evidence="I love néroli", message="I love néroli"
    )
    assert isinstance(stated, StatedScents)
    assert stated.liked[0].note == "neroli"


def test_the_table_class_wins_over_the_model_s():
    stated = check([scent("vanilla", "smoke")])
    assert isinstance(stated, StatedScents)
    assert stated.liked[0] == ScentNote(note="vanilla", scent_class="sweet")


def test_an_unknown_note_takes_the_model_s_class_marked_as_a_guess():
    message = "I really like ambroxan"
    stated = check([scent("ambroxan", "woods")], evidence=message, message=message)
    assert isinstance(stated, StatedScents)
    assert stated.liked[0] == ScentNote(
        note="ambroxan", scent_class="woods", guessed=True
    )


def test_an_unknown_note_without_a_class_keeps_none():
    message = "I really like ambroxan"
    stated = check([scent("ambroxan")], evidence=message, message=message)
    assert isinstance(stated, StatedScents)
    assert stated.liked[0] == ScentNote(note="ambroxan")


@pytest.mark.parametrize("value", ["woody", "not-a-class", "", 3])
def test_a_class_that_is_not_one_of_the_eleven_is_none(value):
    assert ScentInput(note="ambroxan", scent_class=value).scent_class is None


def test_a_class_id_in_other_case_is_read():
    assert ScentInput(note="x", scent_class=" Woods ").scent_class == "woods"


@pytest.mark.parametrize("note", ["", "   ", "x" * 61])
def test_a_note_must_be_1_to_60_characters(note):
    with pytest.raises(ValidationError):
        ScentInput(note=note)


def test_a_refusal_never_carries_the_person_s_text():
    refused = check([scent("secretnote")], evidence="secretnote")
    assert "secretnote" not in repr(refused)


# --- a note is a note, not a phrase


@pytest.mark.parametrize(
    "note",
    [
        "really hate patchouli",
        "vanilla and hate patchouli",
        "no oud",
        "vanilla, amber",
        "rose; iris",
        "a very long note name here",
        "can't stand oud",
        "don’t like musk",
        "I hate patchouli",
        "vanilla and amber",
        "no 5",
        "no.5",
        "vanilla—hate patchouli",
        "hate-patchouli",
        "not-vanilla",
        "avoid-oud",
        "no-oud",
        "dont-like-musk",
        "love/hate",
        "vanilla\\hate",
        "vanilla“and”amber",
        "no\u200boud",
    ],
)
def test_a_phrase_is_not_a_note(note):
    assert not is_a_note(note)


@pytest.mark.parametrize(
    "note",
    [
        "lily of the valley",
        "tonka bean",
        "sea salt",
        "white floral",
        "vanilla",
        "forget-me-not",
        "ylang-ylang",
        "oud",
        "pink pepper",
        "rose de mai",
    ],
)
def test_real_notes_are_notes(note):
    assert is_a_note(note)


def test_a_phrase_is_refused_by_its_place_and_nothing_else():
    message = "I love vanilla and really hate patchouli"
    refused = check(
        [scent("vanilla and hate patchouli")],
        [scent("patchouli"), scent("really hate patchouli")],
        evidence=message,
        message=message,
    )
    assert refused == Refused("not_a_note", liked=(0,), avoided=(1,))
    assert "patchouli" not in repr(refused)


def test_a_bare_string_is_a_note():
    assert ScentInput.model_validate("vanilla") == ScentInput(note="vanilla")


def test_every_quiz_class_term_is_a_note():
    from coolhunter_api.domain.fragrance_quiz import _SCENTS

    terms = [term for spec in _SCENTS.values() for term in spec[3]]
    assert len(terms) == 72
    assert [t for t in terms if not is_a_note(t)] == []


def test_a_phrase_joined_by_a_mark_is_refused_by_its_place():
    message = "I love vanilla—hate patchouli"
    refused = check(
        [scent("vanilla—hate patchouli")], evidence=message, message=message
    )
    assert refused == Refused("not_a_note", liked=(0,))
