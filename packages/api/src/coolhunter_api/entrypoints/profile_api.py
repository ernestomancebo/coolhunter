"""The /v1/profile routes: read, change and forget the signed-in user's profile."""

from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from coolhunter_api.application.colour_study_actions import StudyState
from coolhunter_api.application.fragrance_discovery import FragrancePreview
from coolhunter_api.application.profile_settings import (
    FragranceView,
    PersonalStyleView,
    ProfileChange,
    ProfileView,
    ScentsView,
)
from coolhunter_api.domain.colour import Jewellery, Tan
from coolhunter_api.domain.fragrance import FragranceProfile
from coolhunter_api.domain.fragrance_quiz import (
    FragranceAnswers,
    FragranceQuizDefinition,
)
from coolhunter_api.domain.profile import ScentLists
from coolhunter_api.domain.style_quiz import Answer, QuizDefinition, StyleResult


class SelfieBody(BaseModel):
    """The Blob pathname of an uploaded selfie."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    pathname: str = Field(max_length=300)


class AnswersBody(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    jewellery: Jewellery
    tan: Tan


class StyleAnswersBody(BaseModel):
    """The quiz answers, one per question (the quiz has 8)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    answers: tuple[Answer, ...] = Field(max_length=8)


def profile_router(
    current_user: Callable[..., Awaitable[Any]],
    wiring_of: Callable[[Request], Any],
) -> APIRouter:
    """`current_user` is the sign-in dependency (a SignedIn), `wiring_of` the app's Wiring."""
    router = APIRouter(prefix="/profile")
    User = Annotated[Any, Depends(current_user)]

    @router.get("")
    async def read(request: Request, user: User) -> ProfileView:
        return await wiring_of(request).profile_settings.view(user.key)

    @router.patch("")
    async def change(request: Request, body: ProfileChange, user: User) -> ProfileView:
        return await wiring_of(request).profile_settings.change(user.key, body)

    @router.delete("", status_code=204)
    async def forget(request: Request, user: User) -> Response:
        await wiring_of(request).forget_me(user.key, user.owner)
        return Response(status_code=204)

    study = "/colour-study"

    @router.get(study)
    async def study_state(request: Request, user: User) -> StudyState:
        return await wiring_of(request).study_actions.state(user.key)

    @router.post(study)
    async def study_start(request: Request, user: User) -> StudyState:
        return await wiring_of(request).study_actions.start(user.key)

    @router.post(study + "/selfie")
    async def study_selfie(
        request: Request, body: SelfieBody, user: User
    ) -> StudyState:
        actions = wiring_of(request).study_actions
        return await actions.selfie(user.key, body.pathname, user.owner)

    @router.post(study + "/answers")
    async def study_answers(
        request: Request, body: AnswersBody, user: User
    ) -> StudyState:
        actions = wiring_of(request).study_actions
        return await actions.answer(user.key, body.jewellery, body.tan)

    @router.post(study + "/confirm")
    async def study_confirm(request: Request, user: User) -> StudyState:
        return await wiring_of(request).study_actions.confirm(user.key)

    @router.delete(study, status_code=204)
    async def study_discard(request: Request, user: User) -> Response:
        await wiring_of(request).study_actions.discard(user.key)
        return Response(status_code=204)

    quiz = "/style-quiz"

    @router.get(quiz)
    async def quiz_definition(request: Request, user: User) -> QuizDefinition:
        return wiring_of(request).style_quiz.definition()

    @router.post(quiz + "/preview")
    async def quiz_preview(
        request: Request, body: StyleAnswersBody, user: User
    ) -> StyleResult:
        return wiring_of(request).style_quiz.preview(body.answers)

    @router.put(quiz)
    async def quiz_confirm(
        request: Request, body: StyleAnswersBody, user: User
    ) -> PersonalStyleView:
        return await wiring_of(request).style_quiz.confirm(user.key, body.answers)

    @router.delete(quiz, status_code=204)
    async def quiz_clear(request: Request, user: User) -> Response:
        await wiring_of(request).style_quiz.clear(user.key)
        return Response(status_code=204)

    fragrance_quiz = "/fragrance-quiz"

    @router.get(fragrance_quiz)
    async def fragrance_definition(
        request: Request, user: User
    ) -> FragranceQuizDefinition:
        return wiring_of(request).fragrance_quiz.definition()

    @router.get(fragrance_quiz + "/favorites")
    async def fragrance_favorites(
        request: Request,
        user: User,
        q: Annotated[str, Query(min_length=2, max_length=120)],
    ) -> tuple[FragranceProfile, ...]:
        return await wiring_of(request).fragrance_quiz.search_favorites(q)

    @router.post(fragrance_quiz + "/preview")
    async def fragrance_preview(
        request: Request, body: FragranceAnswers, user: User
    ) -> FragrancePreview:
        return await wiring_of(request).fragrance_quiz.preview(body)

    @router.put(fragrance_quiz)
    async def fragrance_confirm(
        request: Request, body: FragranceAnswers, user: User
    ) -> FragranceView:
        return await wiring_of(request).fragrance_quiz.confirm(user.key, body)

    @router.delete(fragrance_quiz, status_code=204)
    async def fragrance_clear(request: Request, user: User) -> Response:
        await wiring_of(request).fragrance_quiz.clear(user.key)
        return Response(status_code=204)

    scents = "/scents"

    @router.put(scents)
    async def scents_replace(
        request: Request, body: ScentLists, user: User
    ) -> ScentsView | None:
        return await wiring_of(request).profile_settings.replace_scents(user.key, body)

    @router.delete(scents, status_code=204)
    async def scents_clear(request: Request, user: User) -> Response:
        await wiring_of(request).profile_settings.clear_scents(user.key)
        return Response(status_code=204)

    return router
