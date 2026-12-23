"""A shopper's fragrance taste, and discovery candidates ranked against it.

The quiz ranking (`fragrance_ranking.rank_fragrances`) scores quiz answers and
weighs projection. Discovery scores a taste read from the quiz or from the
scents the shopper stated, never both, and shows projection without scoring it.
The weights are the quiz's: favourites 40, notes 30, mood and impression 15,
occasion 10. Each signal counts only when the shopper has it and the candidate
says something about it, and the score is normalised over those.
"""

import re
from collections.abc import Iterable, Sequence
from fractions import Fraction
from typing import Literal

from pydantic import BaseModel, ConfigDict

from coolhunter_api.domain.fragrance import FragranceOccasion, FragranceProfile
from coolhunter_api.domain.fragrance_quiz import (
    FRAGRANCE_FREE,
    UNSURE,
    normalize,
    profile_tags,
    quiz_note_terms,
    ranked_preference_tags,
    scent_class_for,
)
from coolhunter_api.domain.fragrance_ranking import FragranceMatch
from coolhunter_api.domain.profile import Profile

_MODEL = ConfigDict(frozen=True, extra="forbid")

# The provider's occasions as the quiz's occasion ids. Duplicated from
# fragrance_ranking, whose table is private and which this change must not edit.
_OCCASIONS: dict[str, str] = {
    "daytime": "everyday",
    "casual": "everyday",
    "office": "work",
    "evening": "evening",
    "date night": "date",
    "special occasion": "special",
}
_OCCASION_WORDS = {
    "everyday": "everyday wear",
    "work": "the office",
    "evening": "evening wear",
    "date": "a date night",
    "special": "special occasions",
}
_PROJECTION_LABELS = {
    1: "Close to skin",
    2: "Close to skin",
    3: "Moderate",
    4: "Prominent",
    5: "Prominent",
}
_REASON_NOTES = 3

TasteSource = Literal["quiz", "scents", "none"]


def occasion_words(occasion: str) -> str:
    """A quiz occasion id in words ("work" is "the office"); an unknown id as is."""
    return _OCCASION_WORDS.get(occasion, occasion)


def projection_label(projection: int | None) -> str | None:
    """The provider's 1 to 5 projection as a word to show; never a ranking signal."""
    return None if projection is None else _PROJECTION_LABELS.get(projection)


def _dedupe(values: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(values))


def _notes(values: Iterable[str]) -> tuple[str, ...]:
    return _dedupe(n for n in (normalize(v) for v in values) if n)


class FragranceTaste(BaseModel):
    """What discovery knows of a shopper's taste.

    `liked_notes` and `avoided_notes` are normalised note text: the stated
    scents as said, or the quiz classes' provider terms. `moods` are the scent
    class ids the quiz's moods and impressions imply. `occasions` are quiz
    occasion ids. `favourites` are the resolved profiles of the quiz favourites.
    `source` says where the taste came from. `expanded_avoids` are the
    avoided notes that are quiz class terms rather than the person's own words:
    they match forward only, never by a shorter term that begins them.
    """

    model_config = _MODEL

    liked_notes: tuple[str, ...]
    avoided_notes: tuple[str, ...]
    favourites: tuple[FragranceProfile, ...]
    moods: tuple[str, ...]
    occasions: tuple[str, ...]
    fragrance_free: bool
    source: TasteSource = "none"
    expanded_avoids: tuple[str, ...] = ()

    @classmethod
    def empty(cls) -> FragranceTaste:
        return cls(
            liked_notes=(),
            avoided_notes=(),
            favourites=(),
            moods=(),
            occasions=(),
            fragrance_free=False,
        )

    @classmethod
    def from_profile(
        cls, profile: Profile, favourites: Sequence[FragranceProfile]
    ) -> FragranceTaste:
        """The quiz when there is one, else the stated scents; never both."""
        if profile.fragrance is not None:
            answers = profile.fragrance.preferences.answers
            expanded = quiz_note_terms(answers, avoided=True)
            return cls(
                liked_notes=quiz_note_terms(answers),
                avoided_notes=expanded,
                expanded_avoids=expanded,
                favourites=tuple({p.id: p for p in favourites}.values()),
                moods=ranked_preference_tags(answers),
                occasions=tuple(o for o in answers.occasions if o != UNSURE),
                fragrance_free=FRAGRANCE_FREE in answers.avoids,
                source="quiz",
            )
        if profile.scents is not None:
            return cls(
                liked_notes=tuple(n.note for n in profile.scents.liked),
                avoided_notes=tuple(n.note for n in profile.scents.avoided),
                favourites=(),
                moods=(),
                occasions=(),
                fragrance_free=False,
                source="scents",
            )
        return cls.empty()

    @property
    def is_empty(self) -> bool:
        return not (
            self.liked_notes
            or self.avoided_notes
            or self.favourites
            or self.moods
            or self.occasions
            or self.fragrance_free
        )

    def with_request(
        self,
        *,
        liked_notes: Sequence[str] = (),
        avoided_notes: Sequence[str] = (),
        occasion: FragranceOccasion | None = None,
    ) -> FragranceTaste:
        """This taste with a request's own notes on top, for that search only.

        The request is the latest statement, so it wins: a note it likes leaves
        the avoided list and a note it avoids leaves the liked list. A note the
        request both likes and avoids is avoided.
        """
        avoided_now = _notes(avoided_notes)
        liked_now = tuple(n for n in _notes(liked_notes) if n not in avoided_now)
        liked = _dedupe(
            liked_now + tuple(n for n in self.liked_notes if n not in avoided_now)
        )
        avoided = _dedupe(
            avoided_now + tuple(n for n in self.avoided_notes if n not in liked_now)
        )
        occasions = self.occasions
        if occasion is not None and occasion in _OCCASIONS:
            occasions = _dedupe((*occasions, _OCCASIONS[occasion]))
        return self.model_copy(
            update={
                "liked_notes": liked,
                "avoided_notes": avoided,
                # what the request avoids is the person's own word
                "expanded_avoids": tuple(
                    n
                    for n in self.expanded_avoids
                    if n in avoided and n not in avoided_now
                ),
                "occasions": occasions,
            }
        )


# --- matching ---------------------------------------------------------------------


def _words(text: str) -> tuple[str, ...]:
    return tuple(re.findall(r"[^\W_]+", normalize(text)))


def scent_terms(profile: FragranceProfile) -> tuple[str, ...]:
    """Every note and accord the profile carries, normalised."""
    terms = list(profile.accords or ()) + list(profile.key_notes or ())
    if profile.pyramid is not None:
        for layer in (profile.pyramid.top, profile.pyramid.heart, profile.pyramid.base):
            terms.extend(layer or ())
    return _dedupe(t for t in (normalize(term) for term in terms) if t)


def _same_word(a: str, b: str) -> bool:
    """Equal, or one the simple plural of the other ("rose"/"roses", "berry"/"berries")."""
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    return long_ in (short + "s", short + "es") or (
        short.endswith("y") and long_ == short[:-1] + "ies"
    )


def _contains(term: tuple[str, ...], note: tuple[str, ...]) -> bool:
    width = len(note)
    return width > 0 and any(
        all(_same_word(a, b) for a, b in zip(term[i : i + width], note, strict=True))
        for i in range(len(term) - width + 1)
    )


def carries(profile_terms: Sequence[str], note: str) -> bool:
    """Whether a note appears, as whole words, in one of the profile's terms.

    "oud" is carried by "oud wood", "rose" by "turkish roses"; "amber" is not
    carried by "ambergris". One way only: this is evidence for a liked note.
    """
    words = _words(note)
    return any(_contains(_words(term), words) for term in profile_terms)


def clashes(profile_terms: Sequence[str], note: str, *, stated: bool = True) -> bool:
    """Whether an avoided note and one of the profile's terms overlap, either way.

    On the safe side: the note within a term ("oud" in "oud wood") or a term
    that begins the note ("tonka" for "tonka bean"), as whole words with
    simple plurals; never a piece of another word ("rose" in "primrose").
    The shorter-term rule is for notes the person stated (`stated`); a quiz
    class term such as "fresh spicy" matches forward only, so a plain "fresh"
    accord is not dropped by it.
    """
    words = _words(note)
    if not words:
        return False
    for term in profile_terms:
        term_words = _words(term)
        if _contains(term_words, words) or (
            # a shorter term that begins the note: "tonka" for "tonka bean"
            stated
            and 0 < len(term_words) < len(words)
            and _contains(words[: len(term_words)], term_words)
        ):
            return True
    return False


def avoided_in(profile: FragranceProfile, taste: FragranceTaste) -> tuple[str, ...]:
    """The taste's avoided notes the profile carries."""
    terms = scent_terms(profile)
    return tuple(note for note in taste.avoided_notes if _avoids(taste, terms, note))


def _avoids(taste: FragranceTaste, terms: Sequence[str], note: str) -> bool:
    return clashes(terms, note, stated=note not in taste.expanded_avoids)


# --- ranking ----------------------------------------------------------------------


def _listed(items: Sequence[str]) -> str:
    items = list(items)
    if len(items) == 1:
        return items[0]
    return f"{', '.join(items[:-1])} and {items[-1]}"


def _note_groups(notes: Sequence[str]) -> dict[str, tuple[str, ...]]:
    """Liked notes grouped by scent class; a note without a class is its own group."""
    groups: dict[str, list[str]] = {}
    for note in notes:
        groups.setdefault(scent_class_for(note) or f"note:{note}", []).append(note)
    return {key: tuple(value) for key, value in groups.items()}


class _Scorer:
    """The taste, prepared once, and how one candidate fares against it."""

    def __init__(self, taste: FragranceTaste) -> None:
        self.taste = taste
        self.favourite_ids = {p.id for p in taste.favourites}
        self.favourite_terms = _dedupe(
            t for p in taste.favourites for t in scent_terms(p)
        )
        self.favourite_tags = frozenset().union(
            *(profile_tags(p) for p in taste.favourites)
        )
        self.groups = _note_groups(taste.liked_notes)
        self.moods = frozenset(taste.moods)
        self.occasions = frozenset(taste.occasions) & frozenset(_OCCASION_WORDS)

    def assess(
        self, profile: FragranceProfile, seed: FragranceProfile | None = None
    ) -> FragranceMatch | None:
        """The candidate's score and reasons, or None when it must be dropped."""
        taste = self.taste
        if profile.id in self.favourite_ids:
            return None
        terms = scent_terms(profile)
        if taste.avoided_notes and (
            not terms or any(_avoids(taste, terms, n) for n in taste.avoided_notes)
        ):
            return None
        tags = profile_tags(profile)
        weight = 0
        points = Fraction()
        reasons: list[str] = []

        if seed is not None:
            like = set(scent_terms(seed))
            shared = [t for t in terms if t in like][:_REASON_NOTES]
            if shared:
                reasons.append(f"Shares {_listed(shared)} with {seed.name}.")
        if self.favourite_tags and terms:
            weight += 40
            overlap = len(self.favourite_tags & tags)
            points += Fraction(40 * overlap, len(self.favourite_tags))
            shared = [t for t in terms if t in self.favourite_terms][:_REASON_NOTES]
            if shared:
                reasons.append(f"Shares {_listed(shared)} with one of your favourites.")
        if self.groups and terms:
            weight += 30
            hits = sum(
                1
                for notes in self.groups.values()
                if any(carries(terms, n) for n in notes)
            )
            points += Fraction(30 * hits, len(self.groups))
            liked = [n for n in taste.liked_notes if carries(terms, n)]
            if liked:
                reasons.append(f"Has {_listed(liked[:_REASON_NOTES])}, which you like.")
        if self.moods and terms:
            weight += 15
            points += Fraction(15 * len(self.moods & tags), len(self.moods))
        if self.occasions and profile.occasions is not None:
            weight += 10
            offered = {_OCCASIONS[o] for o in profile.occasions if o in _OCCASIONS}
            fit = [o for o in taste.occasions if o in self.occasions & offered]
            points += Fraction(10 * len(fit), len(self.occasions))
            if fit:
                words = [_OCCASION_WORDS[o] for o in fit]
                reasons.append(f"Suited to {_listed(words)}.")

        return FragranceMatch(
            fragrance=profile,
            score=float(points / weight) if weight else 0.0,
            reasons=tuple(reasons),
        )


def _assessed(
    taste: FragranceTaste,
    candidates: Sequence[FragranceProfile],
    seed: FragranceProfile | None = None,
) -> list[FragranceMatch]:
    scorer = _Scorer(taste)
    seen: set[str] = set() if seed is None else {seed.id}
    matches: list[FragranceMatch] = []
    for profile in candidates:
        if profile.id in seen:
            continue
        seen.add(profile.id)
        match = scorer.assess(profile, seed)
        if match is not None:
            matches.append(match)
    return matches


def rank_discovery(
    taste: FragranceTaste,
    candidates: Sequence[FragranceProfile],
    *,
    limit: int = 6,
) -> tuple[FragranceMatch, ...]:
    """Rank discovery candidates against a taste. Nothing when fragrance-free.

    Dropped: a candidate carrying an avoided note, a candidate with no scent
    evidence when avoided notes are set, the taste's favourites and repeats.
    A candidate that matches nothing stays, last, without reasons: the provider
    already chose it. Reasons name only what the candidate verifiably carries,
    and never the shopper's mood.
    """
    if taste.fragrance_free:
        return ()
    return tuple(
        sorted(
            _assessed(taste, candidates),
            key=lambda m: (
                -m.score,
                m.fragrance.house.casefold(),
                m.fragrance.name.casefold(),
                (m.fragrance.concentration or "").casefold(),
                m.fragrance.id,
            ),
        )[:limit]
    )


def follow_provider(
    taste: FragranceTaste,
    candidates: Sequence[FragranceProfile],
    *,
    seed: FragranceProfile | None = None,
    limit: int = 6,
) -> tuple[FragranceMatch, ...]:
    """The candidates the taste allows, in the provider's order (similar, alternatives).

    The same drops as `rank_discovery`, plus the seed itself; the reasons add
    the notes a candidate verifiably shares with the seed.
    """
    if taste.fragrance_free:
        return ()
    return tuple(_assessed(taste, candidates, seed)[:limit])
