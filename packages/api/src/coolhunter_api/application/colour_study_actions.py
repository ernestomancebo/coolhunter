"""The Colour study as direct actions, for the profile page and onboarding.

The same study record and stores as the chat flow, with no model in the loop:
the UI sends the selfie and the answers itself. Nothing from the photo to the
confirmation is a Fact; only `confirm` writes the Season to the Profile, then
clears the study. One study is open per user, and `start` replaces one the chat
began.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from coolhunter_api.application.colour_study import read_selfie
from coolhunter_api.application.ports import (
    Clock,
    ColourStudy,
    ColourStudyStore,
    FaceAnalyser,
    ProfileStore,
    SelfieInbox,
    StudyStep,
)
from coolhunter_api.domain.colour import Jewellery, StudyAnswers, Tan, season_from
from coolhunter_api.domain.profile import NEUTRALS, PALETTES, ColourFact, Season
from coolhunter_api.platform.errors import (
    InvalidPhoto,
    NoFaceFound,
    PhotoTooLarge,
    StudyNotReady,
    TooDark,
)


class StudyState(BaseModel):
    """Where the study stands. `step` is None when none is going on.

    `white_reference` is whether the selfie was balanced by white paper (None
    before a selfie is read).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    step: StudyStep | None = None
    season: Season | None = None
    palette: tuple[str, ...] = ()
    neutrals: tuple[str, ...] = ()
    white_reference: bool | None = None
    confirmed: bool = False


def _state(study: ColourStudy | None, *, confirmed: bool = False) -> StudyState:
    if study is None:
        return StudyState()
    season = study.season
    return StudyState(
        step=study.step,
        season=season,
        palette=PALETTES[season] if season else (),
        neutrals=NEUTRALS[season] if season else (),
        white_reference=(
            study.readout.balanced_by == "paper" if study.readout else None
        ),
        confirmed=confirmed,
    )


class ColourStudyActions:
    def __init__(
        self,
        studies: ColourStudyStore,
        profiles: ProfileStore,
        inbox: SelfieInbox,
        analyser: FaceAnalyser,
        clock: Clock,
    ) -> None:
        self._studies = studies
        self._profiles = profiles
        self._inbox = inbox
        self._analyser = analyser
        self._clock = clock

    async def state(self, user_key: str) -> StudyState:
        return _state(await self._studies.load(user_key))

    async def start(self, user_key: str) -> StudyState:
        """Start, or start over: wait for a selfie."""
        return await self._await_selfie(user_key)

    async def selfie(self, user_key: str, pathname: str, owner: str) -> StudyState:
        """Measure the selfie. A photo that cannot be read raises its error and
        leaves the study awaiting a new one; the inbox deleted the photo."""
        try:
            readout = await read_selfie(self._inbox, self._analyser, pathname, owner)
        except NoFaceFound, TooDark, InvalidPhoto, PhotoTooLarge:
            await self._await_selfie(user_key)
            raise
        study = ColourStudy(
            step="q_jewellery", readout=readout, updated_at=self._clock.now()
        )
        await self._studies.save(user_key, study)
        return _state(study)

    async def answer(self, user_key: str, jewellery: Jewellery, tan: Tan) -> StudyState:
        study = await self._studies.load(user_key)
        if study is None or study.readout is None:
            raise StudyNotReady("send a selfie first")
        answers = StudyAnswers(jewellery=jewellery, tan=tan)
        study = ColourStudy(
            step="playback",
            readout=study.readout,
            answers=answers,
            season=season_from(study.readout, answers),
            updated_at=self._clock.now(),
        )
        await self._studies.save(user_key, study)
        return _state(study)

    async def confirm(self, user_key: str) -> StudyState:
        study = await self._studies.load(user_key)
        if study is None or study.step != "playback" or study.season is None:
            raise StudyNotReady("there is no colour reading to confirm")
        now = self._clock.now()
        profile = await self._profiles.load(user_key)
        profile = profile.set(ColourFact(season=study.season, confirmed_at=now), now)
        await self._profiles.save(user_key, profile)
        await self._studies.clear(user_key)
        return _state(study, confirmed=True).model_copy(update={"step": "confirmed"})

    async def discard(self, user_key: str) -> None:
        await self._studies.clear(user_key)

    async def _await_selfie(self, user_key: str) -> StudyState:
        study = ColourStudy(step="awaiting_selfie", updated_at=self._clock.now())
        await self._studies.save(user_key, study)
        return _state(study)
