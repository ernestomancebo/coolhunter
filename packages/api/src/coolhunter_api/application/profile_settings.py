"""View and change one user's profile for the UI, with the joined and onboarded records.

A step of onboarding is never marked done: `missing_items` derives it from the facts.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from coolhunter_api.application.ports import Clock, ProfileStore
from coolhunter_api.domain.clothing_preferences import (
    ClothingPreferenceChange,
    ClothingPreferences,
    apply_clothing_change,
)
from coolhunter_api.domain.fragrance_quiz import FragrancePreferences
from coolhunter_api.domain.profile import (
    CountryFact,
    CurrencyFact,
    FragranceFact,
    Gender,
    GenderFact,
    OnboardedRecord,
    OnboardingOutcome,
    OnboardingStep,
    PersonalStyleFact,
    Profile,
    Season,
    SizeFact,
    SizeNotation,
)
from coolhunter_api.domain.style_quiz import Affinity, Archetype
from coolhunter_api.platform.errors import InvalidProfileChange

_MODEL = ConfigDict(frozen=True, extra="forbid")


class SizeView(BaseModel):
    model_config = _MODEL

    garment_class: str
    notation: SizeNotation
    value: str


class ColourView(BaseModel):
    model_config = _MODEL

    season: Season
    palette: tuple[str, ...]
    neutrals: tuple[str, ...]


class OnboardingView(BaseModel):
    model_config = _MODEL

    needed: bool
    onboarded: OnboardedRecord | None
    incomplete: tuple[OnboardingStep, ...]
    signal: bool


class PersonalStyleView(BaseModel):
    model_config = _MODEL

    version: int
    confirmed_at: datetime
    affinities: tuple[Affinity, ...]
    primary: tuple[Archetype, ...]
    secondary: tuple[Archetype, ...]
    liked: tuple[str, ...]
    avoided: tuple[str, ...]


class FragranceView(BaseModel):
    model_config = _MODEL

    version: int
    confirmed_at: datetime
    preferences: FragrancePreferences


class ProfileView(BaseModel):
    model_config = _MODEL

    gender: Gender | None
    sizes: tuple[SizeView, ...]
    colour: ColourView | None
    country: str | None
    currency: str | None
    joined_at: datetime | None
    personal_style: PersonalStyleView | None
    fragrance: FragranceView | None
    clothing_preferences: ClothingPreferences
    onboarding: OnboardingView


class SizePatch(BaseModel):
    """A size to set; the value is checked when it becomes a SizeFact."""

    model_config = _MODEL

    garment_class: str
    notation: SizeNotation
    value: str


class ProfileChange(BaseModel):
    model_config = _MODEL

    gender: Gender | None = None
    sizes: tuple[SizePatch, ...] = ()
    clear_sizes: tuple[str, ...] = ()
    country: str | None = None
    currency: str | None = None
    onboarded: Literal["completed", "skipped"] | None = None
    # an optional patch; old request bodies without it still validate
    clothing_preferences: ClothingPreferenceChange | None = None


def missing_items(profile: Profile) -> tuple[OnboardingStep, ...]:
    missing: list[OnboardingStep] = []
    if profile.gender is None:
        missing.append("gender")
    if not profile.sizes:
        missing.append("sizes")
    if profile.colour is None:
        missing.append("colour")
    if profile.country is None:
        missing.append("shopping")
    return tuple(missing)


def needs_onboarding(profile: Profile) -> bool:
    return profile.onboarded is None and profile.is_empty


def personal_style_view(fact: PersonalStyleFact) -> PersonalStyleView:
    result = fact.result
    return PersonalStyleView(
        version=fact.version,
        confirmed_at=fact.confirmed_at,
        affinities=result.affinities,
        primary=result.primary,
        secondary=result.secondary,
        liked=result.liked,
        avoided=result.avoided,
    )


def fragrance_view(fact: FragranceFact) -> FragranceView:
    return FragranceView(
        version=fact.version,
        confirmed_at=fact.confirmed_at,
        preferences=fact.preferences,
    )


def _view(profile: Profile) -> ProfileView:
    incomplete = missing_items(profile)
    colour = profile.colour
    return ProfileView(
        gender=profile.gender.value if profile.gender else None,
        sizes=tuple(
            SizeView(garment_class=s.garment_class, notation=s.notation, value=s.value)
            for s in profile.sizes
        ),
        colour=(
            ColourView(
                season=colour.season, palette=colour.palette, neutrals=colour.neutrals
            )
            if colour
            else None
        ),
        country=profile.country.code if profile.country else None,
        currency=profile.currency.code if profile.currency else None,
        joined_at=profile.joined_at,
        personal_style=(
            personal_style_view(profile.personal_style)
            if profile.personal_style
            else None
        ),
        fragrance=fragrance_view(profile.fragrance) if profile.fragrance else None,
        clothing_preferences=profile.clothing_preferences,
        onboarding=OnboardingView(
            needed=needs_onboarding(profile),
            onboarded=profile.onboarded,
            incomplete=incomplete,
            signal=profile.onboarded is not None and bool(incomplete),
        ),
    )


def _apply(profile: Profile, change: ProfileChange, now: datetime) -> Profile:
    """Raises ValidationError when a country, currency or size is not valid."""
    if change.gender is not None:
        profile = profile.set(GenderFact(value=change.gender, confirmed_at=now), now)
    for garment_class in change.clear_sizes:
        profile = profile.forget_size(garment_class)
    for patch in change.sizes:
        fact = SizeFact(
            garment_class=patch.garment_class,
            notation=patch.notation,
            value=patch.value,
            confirmed_at=now,
        )
        profile = profile.set(fact, now)
    if change.country is not None:
        code = change.country.strip().upper()
        profile = profile.set(CountryFact(code=code, confirmed_at=now), now)
    if change.currency is not None:
        profile = profile.set(CurrencyFact(code=change.currency, confirmed_at=now), now)
    if change.onboarded is not None:
        outcome: OnboardingOutcome = change.onboarded
        profile = profile.mark_onboarded(outcome, now)
    if change.clothing_preferences is not None:
        profile = profile.model_copy(
            update={
                "clothing_preferences": apply_clothing_change(
                    profile.clothing_preferences, change.clothing_preferences, now
                )
            }
        )
    return profile


class ProfileSettings:
    def __init__(self, profiles: ProfileStore, clock: Clock) -> None:
        self._profiles = profiles
        self._clock = clock

    async def view(self, user_key: str) -> ProfileView:
        profile = await self._profiles.load(user_key)
        if profile.joined_at is None:
            now = self._clock.now()
            profile = await self._profiles.mutate(
                user_key, lambda latest: latest.joined(now)
            )
        return _view(profile)

    async def change(self, user_key: str, change: ProfileChange) -> ProfileView:
        now = self._clock.now()
        try:
            profile = await self._profiles.mutate(
                user_key, lambda latest: _apply(latest.joined(now), change, now)
            )
        except ValidationError as error:
            raise InvalidProfileChange("that is not a valid profile change") from error
        return _view(profile)
