"""Rank catalog fragrances against explicit, independently weighted preferences."""

from fractions import Fraction

from pydantic import BaseModel, ConfigDict

from coolhunter_api.domain.fragrance import FragranceProfile
from coolhunter_api.domain.fragrance_quiz import (
    FRAGRANCE_FREE,
    UNSURE,
    FragranceAnswers,
    preference_tags,
    profile_tags,
    tag_label,
    validate_answers,
)

_OCCASIONS = {
    "daytime": "everyday",
    "casual": "everyday",
    "office": "work",
    "evening": "evening",
    "date night": "date",
    "special occasion": "special",
}
_OCCASION_LABELS = {
    "everyday": "Everyday",
    "work": "Work",
    "evening": "Evening",
    "date": "Date",
    "special": "Special occasion",
    "home": "At home",
}
_PROJECTION = {1: "close", 2: "close", 3: "moderate", 4: "prominent", 5: "prominent"}
_PROJECTION_LABELS = {
    "close": "Close to skin",
    "moderate": "Moderate",
    "prominent": "Prominent",
}


class FragranceMatch(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    fragrance: FragranceProfile
    score: float
    reasons: tuple[str, ...]


def _has_scent_evidence(profile: FragranceProfile) -> bool:
    return bool(
        profile.accords
        or profile.key_notes
        or (
            profile.pyramid
            and (profile.pyramid.top or profile.pyramid.heart or profile.pyramid.base)
        )
    )


def rank_fragrances(
    answers: FragranceAnswers,
    favorites: tuple[FragranceProfile, ...],
    candidates: tuple[FragranceProfile, ...],
) -> tuple[FragranceMatch, ...]:
    validate_answers(answers)
    if FRAGRANCE_FREE in answers.avoids:
        return ()
    favorite_ids = {favorite.provider_id for favorite in answers.favourites}
    avoided = set(answers.avoids)
    favorite_tags = (
        set().union(*(profile_tags(p) for p in favorites if p.id in favorite_ids))
        - avoided
    )
    liked = set(answers.notes) - {UNSURE}
    goals = preference_tags(answers) - avoided
    # Quiz occasions the provider cannot express (such as "home") stay unknown.
    occasions = set(answers.occasions) & set(_OCCASIONS.values())
    projection = answers.projection
    no_signals = not (
        favorite_tags or liked or goals or occasions or projection != UNSURE
    )
    matches: list[FragranceMatch] = []
    seen: set[str] = set()

    for profile in candidates:
        if profile.id in seen or profile.id in favorite_ids:
            continue
        seen.add(profile.id)
        tags = profile_tags(profile)
        has_evidence = _has_scent_evidence(profile)
        if avoided & tags or (avoided and not has_evidence):
            continue
        weight = 0
        points = Fraction()
        reasons: list[str] = []
        signals = (
            (
                40,
                favorite_tags,
                tags,
                has_evidence,
                "Related to your favourites",
                tag_label,
            ),
            (30, liked, tags, has_evidence, "Your selected scents", tag_label),
            (
                15,
                goals,
                tags,
                has_evidence,
                "Fits your desired feeling or impression",
                tag_label,
            ),
            (
                10,
                occasions,
                {_OCCASIONS[o] for o in profile.occasions or () if o in _OCCASIONS},
                profile.occasions is not None,
                "Fits your occasion",
                _OCCASION_LABELS.__getitem__,
            ),
        )
        for importance, wanted, available, known, reason, label in signals:
            if not wanted or not known:
                continue
            weight += importance
            overlap = wanted & available
            points += Fraction(importance * len(overlap), len(wanted))
            if overlap:
                reasons.append(
                    f"{reason}: {', '.join(sorted(label(tag) for tag in overlap))}"
                )
        band = (
            _PROJECTION.get(profile.projection)
            if profile.projection is not None
            else None
        )
        if projection != UNSURE and band is not None:
            weight += 5
            if band == projection:
                points += 5
                reasons.append(
                    f"Matches your preferred projection: {_PROJECTION_LABELS[projection]}"
                )
        score = float(points / weight) if weight else 0.0
        scent_answered = bool(favorite_tags or liked or goals)
        if scent_answered and not tags & (favorite_tags | liked | goals):
            continue
        if score > 0 or no_signals:
            matches.append(
                FragranceMatch(
                    fragrance=profile,
                    score=score,
                    reasons=tuple(reasons) or ("A fragrance to explore.",),
                )
            )

    return tuple(
        sorted(
            matches,
            key=lambda m: (
                -m.score,
                m.fragrance.house.casefold(),
                m.fragrance.name.casefold(),
                (m.fragrance.concentration or "").casefold(),
                m.fragrance.id,
            ),
        )[:3]
    )
