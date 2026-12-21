"""The fragrance profile use case. Only confirmation persists the quiz answers."""

from coolhunter_api.application.fragrance_discovery import (
    FragranceDiscovery,
    FragrancePreview,
)
from coolhunter_api.application.ports import Clock, ProfileStore
from coolhunter_api.application.profile_settings import FragranceView, fragrance_view
from coolhunter_api.domain.fragrance import FragranceProfile
from coolhunter_api.domain.fragrance_quiz import (
    FRAGRANCE_QUIZ,
    FragranceAnswers,
    FragranceQuizDefinition,
    validate_answers,
)
from coolhunter_api.domain.profile import FragranceFact


class FragranceQuiz:
    def __init__(
        self, profiles: ProfileStore, clock: Clock, discovery: FragranceDiscovery
    ) -> None:
        self._profiles = profiles
        self._clock = clock
        self._discovery = discovery

    def definition(self) -> FragranceQuizDefinition:
        return FRAGRANCE_QUIZ

    async def search_favorites(self, query: str) -> tuple[FragranceProfile, ...]:
        return await self._discovery.search_favorites(query)

    async def preview(self, answers: FragranceAnswers) -> FragrancePreview:
        validate_answers(answers)
        return await self._discovery.preview(answers)

    async def confirm(self, user_key: str, answers: FragranceAnswers) -> FragranceView:
        validate_answers(answers)
        preferences = await self._discovery.preferences(answers)
        # An independent profile edit may complete during fragrance lookup.
        now = self._clock.now()
        fact = FragranceFact(
            version=FRAGRANCE_QUIZ.version,
            confirmed_at=now,
            preferences=preferences,
        )
        await self._profiles.mutate(
            # the quiz supersedes the stated scents: no moment holds both
            user_key,
            lambda latest: latest.joined(now).set(fact, now).forget("scents"),
        )
        return fragrance_view(fact)

    async def clear(self, user_key: str) -> None:
        await self._profiles.mutate(
            user_key,
            # clears the quiz fact and the stated scents together
            lambda latest: (
                latest
                if latest.fragrance is None and latest.scents is None
                else latest.forget("fragrance").forget("scents")
            ),
        )
