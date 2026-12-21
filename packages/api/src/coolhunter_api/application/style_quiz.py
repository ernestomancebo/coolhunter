"""The personal style quiz as a use case: show it, score it, keep or drop the result.

A confirm validates by scoring before it saves, so a bad answer set changes nothing.
"""

from __future__ import annotations

from coolhunter_api.application.ports import Clock, ProfileStore
from coolhunter_api.application.profile_settings import (
    PersonalStyleView,
    personal_style_view,
)
from coolhunter_api.domain.profile import PersonalStyleFact
from coolhunter_api.domain.style_quiz import (
    QUIZ,
    Answer,
    QuizDefinition,
    StyleResult,
    score_answers,
)


class StyleQuiz:
    def __init__(self, profiles: ProfileStore, clock: Clock) -> None:
        self._profiles = profiles
        self._clock = clock

    def definition(self) -> QuizDefinition:
        return QUIZ

    def preview(self, answers: tuple[Answer, ...]) -> StyleResult:
        """Score the answers without saving. Raises InvalidStyleQuiz."""
        return score_answers(answers)

    async def confirm(
        self, user_key: str, answers: tuple[Answer, ...]
    ) -> PersonalStyleView:
        now = self._clock.now()
        result = score_answers(answers)
        fact = PersonalStyleFact(
            version=QUIZ.version, answers=answers, result=result, confirmed_at=now
        )
        profile = await self._profiles.mutate(
            user_key, lambda latest: latest.joined(now).set(fact, now)
        )
        assert profile.personal_style is not None
        return personal_style_view(profile.personal_style)

    async def clear(self, user_key: str) -> None:
        await self._profiles.mutate(
            user_key,
            lambda latest: (
                latest
                if latest.personal_style is None
                else latest.forget("personal_style")
            ),
        )
