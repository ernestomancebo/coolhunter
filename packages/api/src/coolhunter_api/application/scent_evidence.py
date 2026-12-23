"""The scents a shopper states in the chat, checked before they are saved.

The same evidence rule as the profile facts (ADR 0020): a literal span of the
person's latest message, at most 200 characters, that names each note, and
nothing saved for someone else or from a message that speaks of another person.
A note's class comes from the quiz's term lists when they know it; else the
model's proposal, one of the 11 class ids, kept as a guess; else none. While a
fragrance quiz is on file nothing is saved: the quiz supersedes stated scents.
Plain rules, no model. A refusal names list positions, never the person's words.
"""

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from coolhunter_api.application.profile_enrichment import (
    _EDGE_PUNCTUATION,
    _RELATIONS,
    MAX_EVIDENCE_CHARS,
    _plain,
    _said,
    names_someone_else,
)
from coolhunter_api.domain.fragrance_quiz import (
    SCENT_CLASSES,
    normalize,
    scent_class_for,
)
from coolhunter_api.domain.profile import MAX_SCENTS, ScentNote

# the quiz's 11 class ids, as the model may name them
ScentClass = Literal[
    "citrus",
    "green",
    "water",
    "floral",
    "fruit",
    "woods",
    "moss",
    "sweet",
    "spice",
    "smoke",
    "musk",
]

# the longest note the profile keeps
MAX_NOTE_CHARS = 60
# the most words a note has ("lily of the valley")
MAX_NOTE_WORDS = 4
# words that make a phrase of what should be a note: a liking or avoiding, a
# negation or a conjunction ("really hate patchouli", "vanilla and amber")
_PHRASE_WORDS = frozenset(
    {
        "love",
        "loves",
        "like",
        "likes",
        "hate",
        "hates",
        "avoid",
        "avoids",
        "can't",
        "cant",
        "cannot",
        "don't",
        "dont",
        "not",
        "no",
        "nor",
        "and",
        "but",
        "or",
        "also",
    }
)


# real notes whose hyphens join them into one word; every other hyphen parts
# words, so a phrase cannot pass as a note by being hyphenated
_HYPHENATED_NOTES = frozenset({"forget-me-not", "ylang-ylang"})


def is_a_note(text: str) -> bool:
    """Whether `text` is one note ("tonka bean", "lily of the valley"), not a
    phrase about notes: at most 4 words, no list mark (comma, semicolon) and no
    word of liking, avoiding, negation or joining."""
    plain = normalize(text.replace("’", "'"))
    if "," in plain or ";" in plain:
        return False
    words: list[str] = []
    for token in plain.split():
        if token.strip(_EDGE_PUNCTUATION) in _HYPHENATED_NOTES:
            words.append(token.strip(_EDGE_PUNCTUATION))
        else:
            # every mark but an apostrophe parts words: "hate-patchouli",
            # "love/hate", "no.5" and "vanilla—hate patchouli" are phrases
            words.extend(re.findall(r"[\w']+", token))
    return 0 < len(words) <= MAX_NOTE_WORDS and not _PHRASE_WORDS.intersection(words)


def not_notes(values: list[str]) -> tuple[int, ...]:
    """The places of the values that are phrases, not notes."""
    return tuple(i for i, value in enumerate(values) if not is_a_note(value))


class ScentInput(BaseModel):
    """One note as the model passes it, with the class it proposes, if any."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    note: str = Field(min_length=1, max_length=MAX_NOTE_CHARS)
    scent_class: ScentClass | None = None

    @model_validator(mode="before")
    @classmethod
    def _bare(cls, value: object) -> object:
        # a model may send a bare note for the object
        return {"note": value} if isinstance(value, str) else value

    @field_validator("note", mode="before")
    @classmethod
    def _stripped(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("scent_class", mode="before")
    @classmethod
    def _known_or_none(cls, value: object) -> object:
        # a class outside the 11 is no class: the note is still kept
        if not isinstance(value, str):
            return None
        value = value.strip().casefold()
        return value if value in SCENT_CLASSES else None


ScentRefusal = Literal[
    "for_someone_else",
    "whose_unclear",
    "quiz_on_file",
    "nothing_to_save",
    "too_many",
    "not_a_note",
    "conflict",
    "unsupported",
]


@dataclass(frozen=True, slots=True)
class Refused:
    """Why nothing was saved, and which notes (by position in each list) it was."""

    reason: ScentRefusal
    liked: tuple[int, ...] = ()
    avoided: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class StatedScents:
    """The notes to save, normalised and classed."""

    liked: tuple[ScentNote, ...]
    avoided: tuple[ScentNote, ...]


# a possessive and a relation ("my sister", "his boyfriend"), or he or she: wider
# than the profile facts' rule, since a taste is said with any verb ("loves")
_ANOTHER_PERSON = re.compile(
    rf"\b(?:my|his|her|their|our|your) (?:\w+ )?(?:{_RELATIONS})\b"
    r"|\b(?:he|she|him|his|hers)\b"
)


def speaks_of_someone_else(message: str) -> bool:
    """Whether the message speaks of another person, so its scents may not be
    the shopper's own. Conservative: "my sister loves oud" and "she likes it"
    match; a message only about "I" and "me" never does."""
    return names_someone_else(message) or bool(_ANOTHER_PERSON.search(_plain(message)))


def _unique(notes: list[ScentInput]) -> list[tuple[int, ScentInput]]:
    """Each note once (normalised), with its first position."""
    seen: set[str] = set()
    kept = []
    for index, note in enumerate(notes):
        key = normalize(note.note)
        if key not in seen:
            seen.add(key)
            kept.append((index, note))
    return kept


def _supported(note: ScentInput, quote: str) -> bool:
    return _said(normalize(note.note), normalize(quote))


def _classed(note: ScentInput) -> ScentNote:
    known = scent_class_for(note.note)
    if known is not None:
        # the table's class; the model's proposal is ignored
        return ScentNote(note=note.note, scent_class=known)
    if note.scent_class is not None:
        return ScentNote(note=note.note, scent_class=note.scent_class, guessed=True)
    return ScentNote(note=note.note)


def check_stated_scents(
    liked: list[ScentInput],
    avoided: list[ScentInput],
    evidence: str,
    message: str,
    *,
    for_someone_else: bool,
    quiz_on_file: bool,
) -> StatedScents | Refused:
    """The scents to save from the latest `message`, or why none are.

    `evidence` is the quote the model copied from `message`; every note must be
    in it as whole words. `for_someone_else` is the call's or the turn's.
    """
    if for_someone_else:
        return Refused("for_someone_else")
    if speaks_of_someone_else(message):
        return Refused("whose_unclear")
    if quiz_on_file:
        return Refused("quiz_on_file")
    if not liked and not avoided:
        return Refused("nothing_to_save")
    if len(liked) > MAX_SCENTS or len(avoided) > MAX_SCENTS:
        return Refused("too_many")
    phrases_liked = not_notes([n.note for n in liked])
    phrases_avoided = not_notes([n.note for n in avoided])
    if phrases_liked or phrases_avoided:
        return Refused("not_a_note", liked=phrases_liked, avoided=phrases_avoided)
    liked_kept, avoided_kept = _unique(liked), _unique(avoided)
    both = {normalize(n.note) for _, n in liked_kept} & {
        normalize(n.note) for _, n in avoided_kept
    }
    if both:
        return Refused(
            "conflict",
            liked=tuple(i for i, n in liked_kept if normalize(n.note) in both),
            avoided=tuple(i for i, n in avoided_kept if normalize(n.note) in both),
        )
    quote = evidence.strip()
    stated = len(quote) <= MAX_EVIDENCE_CHARS and _said(quote, message)
    missing_liked = tuple(
        i for i, n in liked_kept if not (stated and _supported(n, quote))
    )
    missing_avoided = tuple(
        i for i, n in avoided_kept if not (stated and _supported(n, quote))
    )
    if missing_liked or missing_avoided:
        return Refused("unsupported", liked=missing_liked, avoided=missing_avoided)
    return StatedScents(
        liked=tuple(_classed(n) for _, n in liked_kept),
        avoided=tuple(_classed(n) for _, n in avoided_kept),
    )
