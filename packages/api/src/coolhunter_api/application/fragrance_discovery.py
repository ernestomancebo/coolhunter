"""Bounded read-only fragrance discovery and preference derivation."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Literal

from pydantic import BaseModel, ConfigDict

from coolhunter_api.application.ports import FragranceCatalog
from coolhunter_api.domain.fragrance import FragranceProfile
from coolhunter_api.domain.fragrance_quiz import (
    FRAGRANCE_FREE,
    UNSURE,
    FragranceAnswers,
    FragrancePreferences,
    derive_affinities,
    ranked_preference_tags,
    validate_answers,
)
from coolhunter_api.domain.fragrance_ranking import FragranceMatch, rank_fragrances
from coolhunter_api.platform.errors import (
    FragranceCatalogUnavailable,
    InvalidFragranceQuiz,
)

_ACCORDS = {
    "citrus": "citrus",
    "green": "green",
    "water": "aquatic",
    "floral": "floral",
    "fruit": "fruity",
    "woods": "woody",
    "moss": "earthy",
    "sweet": "sweet",
    "spice": "spicy",
    "smoke": "leather",
    "musk": "musky",
}
_OCCASION = {
    "everyday": "casual",
    "work": "office",
    "evening": "evening",
    "date": "date night",
    "special": "special occasion",
}


class FragrancePreview(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    preferences: FragrancePreferences
    matches: tuple[FragranceMatch, ...]
    availability: Literal["ready", "partial", "unavailable"]


async def _collect[T](
    work: list[Callable[[], Awaitable[T]]], deadline: float, slots: asyncio.Semaphore
) -> tuple[list[T], bool]:
    """Keep completed successes and cancel unfinished calls at the shared deadline."""
    if not work:
        return [], False

    async def invoke(call: Callable[[], Awaitable[T]]) -> T | None:
        async with slots:
            try:
                return await call()
            except FragranceCatalogUnavailable:
                return None

    tasks = [asyncio.create_task(invoke(call)) for call in work]
    try:
        done, pending = await asyncio.wait(
            tasks, timeout=max(0, deadline - asyncio.get_running_loop().time())
        )
        outcomes = [task.result() for task in tasks if task in done]
        return [result for result in outcomes if result is not None], bool(
            pending
        ) or any(result is None for result in outcomes)
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


class FragranceDiscovery:
    def __init__(self, catalog: FragranceCatalog, timeout: float = 8.0) -> None:
        self._catalog = catalog
        self._timeout = timeout

    async def search_favorites(self, query: str) -> tuple[FragranceProfile, ...]:
        query = query.strip()
        if not 2 <= len(query) <= 120:
            raise InvalidFragranceQuiz(
                "Enter a fragrance name between 2 and 120 characters."
            )
        try:
            async with asyncio.timeout(self._timeout):
                return await self._catalog.search(query=query, limit=10)
        except TimeoutError:
            raise FragranceCatalogUnavailable() from None

    async def _favorites(
        self, answers: FragranceAnswers, deadline: float, slots: asyncio.Semaphore
    ) -> tuple[tuple[FragranceProfile, ...], bool]:
        calls: list[Callable[[], Awaitable[FragranceProfile | None]]] = [
            lambda id=f.provider_id, label=f.label: self._catalog.lookup(
                id, label=label
            )
            for f in answers.favourites
            if f.provider_id is not None
        ]
        results, failed = await _collect(calls, deadline, slots)
        return tuple(result for result in results if result is not None), failed

    async def preferences(self, answers: FragranceAnswers) -> FragrancePreferences:
        validate_answers(answers)
        favorites: tuple[FragranceProfile, ...] = ()
        if FRAGRANCE_FREE not in answers.avoids:
            deadline = asyncio.get_running_loop().time() + self._timeout
            favorites, _ = await self._favorites(
                answers, deadline, asyncio.Semaphore(3)
            )
        return derive_affinities(answers, favorites)

    async def preview(self, answers: FragranceAnswers) -> FragrancePreview:
        validate_answers(answers)
        if FRAGRANCE_FREE in answers.avoids:
            return FragrancePreview(
                preferences=derive_affinities(answers, ()),
                matches=(),
                availability="ready",
            )
        deadline = asyncio.get_running_loop().time() + self._timeout
        slots = asyncio.Semaphore(3)
        favorites, missing_favorite = await self._favorites(answers, deadline, slots)
        preferences = derive_affinities(answers, favorites)
        calls: list[Callable[[], Awaitable[tuple[FragranceProfile, ...]]]] = [
            lambda profile=profile: self._catalog.similar(profile, limit=10)
            for profile in favorites
        ]
        scents = sorted(set(answers.notes) - {UNSURE})
        if not scents:
            scents = [
                tag
                for tag in ranked_preference_tags(answers)
                if tag not in answers.avoids
            ]
        for tag in scents[:3]:
            calls.append(
                lambda accord=_ACCORDS[tag]: self._catalog.search(
                    accord=accord, limit=15
                )
            )
        if not calls:
            occasion = next(
                (_OCCASION[o] for o in answers.occasions if o in _OCCASION), None
            )
            calls.append(lambda: self._catalog.search(occasion=occasion, limit=15))

        pages, failed = await _collect(calls, deadline, slots)
        candidates: dict[str, FragranceProfile] = {}
        for page in pages:
            for profile in page:
                if len(candidates) < 100:
                    candidates.setdefault(profile.id, profile)
        availability = "ready"
        if failed or missing_favorite:
            availability = "partial" if pages or favorites else "unavailable"
        return FragrancePreview(
            preferences=preferences,
            matches=rank_fragrances(answers, favorites, tuple(candidates.values())),
            availability=availability,
        )
