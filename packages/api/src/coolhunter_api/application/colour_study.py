"""The Colour study as a state machine, one user turn at a time.

    awaiting_selfie -> q_jewellery -> q_tan -> playback -> confirmed

The selfie is taken from the inbox (which deletes it), measured, and only the
ColourReadout is stored between turns. "confirmed" saves the Season to the
Profile and clears the study, so the readout numbers go too. At any step the
user may cancel (the study is dropped) or restart (back to awaiting_selfie); at
playback, "no" offers a retake or adjusting the answers.

Answers are read with plain keyword rules, so the same words always lead to the
same step; the chat app can offer them as quick replies. The fixed lines are said
through a Phrasebook; PHRASES names the words each wording must keep, among them
the answer options the keyword rules read.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict

from coolhunter_api.application.phrasebook import AS_WRITTEN, Phrase, Phrasebook
from coolhunter_api.application.ports import (
    Clock,
    ColourStudy,
    ColourStudyStore,
    FaceAnalyser,
    ProfileStore,
    SelfieInbox,
    StudyStep,
)
from coolhunter_api.domain.colour import (
    Balance,
    ColourReadout,
    HairSource,
    Jewellery,
    StudyAnswers,
    Tan,
    measure,
    season_from,
)
from coolhunter_api.domain.profile import PALETTES, ColourFact, Season
from coolhunter_api.platform.errors import (
    InvalidPhoto,
    NoFaceFound,
    PhotoTooLarge,
    TooDark,
)

_MODEL = ConfigDict(frozen=True, extra="forbid")

# how many Palette colours playback names
PLAYBACK_COLOURS = 4

ASK_SELFIE = (
    "Let's find your colours. Send one selfie in daylight, with no filter and "
    "ideally no makeup, holding a sheet of white paper next to your face. "
    "I delete the photo as soon as I've measured it."
)
ASK_JEWELLERY = "Which suits you better: gold jewellery, silver, both, or not sure?"
ASK_TAN = "In the sun, do you tan or burn? Tan, burn, both, or not sure?"
MEASURED = "Thanks, I've measured your photo and deleted it."
OFFER_RETAKE = "No problem. Do you want to retake the selfie, or adjust your answers?"
NOT_CAUGHT = "Sorry, I didn't catch that."
CANCELLED = "Okay, I've stopped the colour study and kept nothing from it."
NO_STUDY = "We're not doing a colour study right now. Ask me to find your colours to start one."
STILL_NEED_SELFIE = "I still need your selfie."
RETAKE: dict[type[Exception], str] = {
    NoFaceFound: (
        "I couldn't find a face in that photo. Could you send another, facing "
        "the camera in daylight?"
    ),
    TooDark: (
        "That photo is too dark for me to read your colours. Could you take "
        "another by a window in daylight?"
    ),
    InvalidPhoto: "I couldn't open that photo. Could you send it again as a JPEG or PNG?",
    PhotoTooLarge: "That photo is too large. Could you send a smaller one?",
}


# the fixed lines, and the words every wording of each must keep
PHRASES: tuple[Phrase, ...] = (
    Phrase(
        ASK_SELFIE,
        ("selfie", "daylight", "filter", "makeup", "white paper", "delete"),
    ),
    Phrase(ASK_JEWELLERY, ("gold", "silver", "both", "not sure")),
    Phrase(ASK_TAN, ("tan", "burn", "both", "not sure")),
    Phrase(MEASURED, ("measured", "deleted")),
    Phrase(OFFER_RETAKE, ("retake", "adjust", "answers")),
    Phrase(NOT_CAUGHT),
    Phrase(CANCELLED, ("colour study", "nothing")),
    Phrase(NO_STUDY, ("find your colours",)),
    Phrase(STILL_NEED_SELFIE, ("selfie",)),
    Phrase(RETAKE[NoFaceFound], ("face", "daylight")),
    Phrase(RETAKE[TooDark], ("dark", "daylight")),
    Phrase(RETAKE[InvalidPhoto], ("JPEG", "PNG")),
    Phrase(RETAKE[PhotoTooLarge], ("smaller",)),
)


def _retake(error: Exception) -> str:
    return next(text for kind, text in RETAKE.items() if isinstance(error, kind))


def _matches(pattern: str, text: str) -> bool:
    return re.search(pattern, text) is not None


_CANCEL = r"\b(cancel|stop|never ?mind|quit)\b"
_RESTART = r"\b(restart|start (over|again))\b"
_UNSURE = r"\b(not sure|unsure|no idea|don'?t know|dunno|skip)\b"
_RETAKE = r"\b(retake|new (selfie|photo|picture)|another (selfie|photo|picture))\b"
_ADJUST = r"\b(adjust|change)\b|\banswers?\b"
_NO = r"\b(no|nope|nah|wrong|not (really|right|quite|me))\b"
_YES = r"\b(yes|yeah|yep|yup|right|correct|exactly|sure|ok|okay|that'?s me)\b"


def _jewellery(text: str) -> Jewellery | None:
    gold, silver = _matches(r"\bgold", text), _matches(r"\bsilver", text)
    if (gold and silver) or _matches(r"\bboth\b", text):
        return "both"
    if gold:
        return "gold"
    if silver:
        return "silver"
    return "unsure" if _matches(_UNSURE, text) else None


def _tan(text: str) -> Tan | None:
    tans, burns = _matches(r"\btan", text), _matches(r"\bburn", text)
    if (tans and burns) or _matches(r"\bboth\b", text):
        return "both"
    if tans:
        return "tans"
    if burns:
        return "burns"
    return "unsure" if _matches(_UNSURE, text) else None


def playback_text(
    season: Season, balanced_by: Balance, hair_source: HairSource = "hair"
) -> str:
    """'Soft Autumn: olive, camel, rust, warm teal. Right?'"""
    colours = ", ".join(PALETTES[season][:PLAYBACK_COLOURS])
    line = f"{season}: {colours}. Right?"
    if hair_source == "eyebrows":
        line = "Your hair didn't show, so I read its colour from your eyebrows. " + line
    if balanced_by == "gray_world":
        return "I couldn't see the white paper, so this is a rougher read. " + line
    return line


def _playback(season: Season, readout: ColourReadout) -> str:
    return playback_text(season, readout.balanced_by, readout.hair_source)


class StudyTurn(BaseModel):
    """What one turn of the study says, and the step it leaves the study at.

    `step` is None when no study is going on (cancelled, or never started).
    `season` and `palette` are set at playback and on confirmation, for the
    palette swatch.
    """

    model_config = _MODEL

    text: str
    step: StudyStep | None
    season: Season | None = None
    palette: tuple[str, ...] = ()


class ColourStudyFlow:
    def __init__(
        self,
        studies: ColourStudyStore,
        profiles: ProfileStore,
        inbox: SelfieInbox,
        analyser: FaceAnalyser,
        clock: Clock,
        phrases: Phrasebook = AS_WRITTEN,
    ) -> None:
        self._studies = studies
        self._profiles = profiles
        self._inbox = inbox
        self._analyser = analyser
        self._clock = clock
        self._say = phrases.say

    async def start(self, user_key: str) -> StudyTurn:
        """Start, or start over: ask for a selfie and wait for it."""
        await self._await_selfie(user_key)
        return StudyTurn(text=self._say(ASK_SELFIE), step="awaiting_selfie")

    async def cancel(self, user_key: str) -> StudyTurn:
        await self._studies.clear(user_key)
        return StudyTurn(text=self._say(CANCELLED), step=None)

    async def selfie(self, user_key: str, pathname: str, owner: str) -> StudyTurn:
        """Measure the uploaded selfie and ask the first question.

        The shopper graph routes a photo here only while the study is at
        awaiting_selfie; any other photo is deleted unread. Called directly at
        a later step, a selfie restarts the study from the questions. The
        inbox deletes the selfie whatever happens. A photo it cannot read
        asks for a retake; an outside failure (UpstreamError) propagates.
        """
        try:
            image = await self._inbox.take(pathname, owner)
            samples = await self._analyser.analyse(image)
        except (NoFaceFound, TooDark, InvalidPhoto, PhotoTooLarge) as error:
            await self._await_selfie(user_key)
            return StudyTurn(text=self._say(_retake(error)), step="awaiting_selfie")
        study = ColourStudy(
            step="q_jewellery", readout=measure(samples), updated_at=self._clock.now()
        )
        await self._studies.save(user_key, study)
        return StudyTurn(
            text=f"{self._say(MEASURED)} {self._say(ASK_JEWELLERY)}",
            step="q_jewellery",
        )

    async def answer(self, user_key: str, text: str) -> StudyTurn:
        """A text message while the study is going on."""
        study = await self._studies.load(user_key)
        if study is None:
            return StudyTurn(text=self._say(NO_STUDY), step=None)
        words = text.lower()
        if _matches(_CANCEL, words):
            return await self.cancel(user_key)
        if _matches(_RESTART, words):
            return await self.start(user_key)
        if study.step == "awaiting_selfie":
            return StudyTurn(
                text=f"{self._say(STILL_NEED_SELFIE)} {self._say(ASK_SELFIE)}",
                step="awaiting_selfie",
            )
        if study.step == "q_jewellery":
            return await self._jewellery_answer(user_key, study, words)
        if study.step == "q_tan":
            return await self._tan_answer(user_key, study, words)
        return await self._playback_answer(user_key, study, words)

    async def _await_selfie(self, user_key: str) -> None:
        study = ColourStudy(step="awaiting_selfie", updated_at=self._clock.now())
        await self._studies.save(user_key, study)

    async def _save(self, user_key: str, study: ColourStudy, **changes: object) -> None:
        data = study.model_dump() | changes | {"updated_at": self._clock.now()}
        await self._studies.save(user_key, ColourStudy.model_validate(data))

    async def _jewellery_answer(
        self, user_key: str, study: ColourStudy, words: str
    ) -> StudyTurn:
        jewellery = _jewellery(words)
        if jewellery is None:
            return StudyTurn(
                text=f"{self._say(NOT_CAUGHT)} {self._say(ASK_JEWELLERY)}",
                step="q_jewellery",
            )
        answers = study.answers.model_copy(update={"jewellery": jewellery})
        await self._save(user_key, study, step="q_tan", answers=answers.model_dump())
        return StudyTurn(text=self._say(ASK_TAN), step="q_tan")

    async def _tan_answer(
        self, user_key: str, study: ColourStudy, words: str
    ) -> StudyTurn:
        tan = _tan(words)
        if tan is None:
            return StudyTurn(
                text=f"{self._say(NOT_CAUGHT)} {self._say(ASK_TAN)}", step="q_tan"
            )
        assert study.readout is not None
        answers = study.answers.model_copy(update={"tan": tan})
        season = season_from(study.readout, answers)
        await self._save(
            user_key,
            study,
            step="playback",
            answers=answers.model_dump(),
            season=season,
        )
        return StudyTurn(
            text=_playback(season, study.readout),
            step="playback",
            season=season,
            palette=PALETTES[season],
        )

    async def _playback_answer(
        self, user_key: str, study: ColourStudy, words: str
    ) -> StudyTurn:
        if _matches(_RETAKE, words):
            return await self.start(user_key)
        if _matches(_ADJUST, words):
            await self._save(
                user_key,
                study,
                step="q_jewellery",
                answers=StudyAnswers().model_dump(),
                season=None,
            )
            return StudyTurn(text=self._say(ASK_JEWELLERY), step="q_jewellery")
        if _matches(_NO, words) or _matches(_UNSURE, words):
            return StudyTurn(text=self._say(OFFER_RETAKE), step="playback")
        if _matches(_YES, words):
            return await self._confirm(user_key, study)
        assert study.readout is not None and study.season is not None
        return StudyTurn(
            text=f"{self._say(NOT_CAUGHT)} {_playback(study.season, study.readout)}",
            step="playback",
            season=study.season,
            palette=PALETTES[study.season],
        )

    async def _confirm(self, user_key: str, study: ColourStudy) -> StudyTurn:
        assert study.season is not None
        now = self._clock.now()
        profile = await self._profiles.load(user_key)
        profile = profile.set(ColourFact(season=study.season, confirmed_at=now), now)
        await self._profiles.save(user_key, profile)
        await self._studies.clear(user_key)
        palette = PALETTES[study.season]
        colours = ", ".join(palette[:PLAYBACK_COLOURS])
        return StudyTurn(
            text=(
                f"Saved: you're a {study.season}. I'll put colours like {colours} "
                "first when we shop."
            ),
            step="confirmed",
            season=study.season,
            palette=palette,
        )
