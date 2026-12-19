"""The Colour study as a state machine, one user turn at a time.

    awaiting_selfie -> q_jewellery -> q_tan -> playback -> confirmed

The selfie is taken from the inbox (which deletes it), measured, and only the
ColourReadout is stored between turns. "confirmed" saves the Season to the
Profile and clears the study, so the readout numbers go too. At any step the
user may cancel (the study is dropped) or restart (back to awaiting_selfie); at
playback, "no" offers a retake or adjusting the answers.

A reply is read in two moves. `classify` asks the IntentClassifier which of the
step's intents (INTENTS) the reply expresses, given the question the step last
asked; `answer` then acts on that label. The shopper graph routes on the label
in between, so "help" and "forget" leave the study for their own nodes. No label
(the classifier is unsure, or down) is a reply the study did not catch. The fixed
lines are said through a Phrasebook; PHRASES names the words each wording must
keep, among them the answer options the questions offer.
"""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict

from coolhunter_api.application.phrasebook import AS_WRITTEN, Phrase, Phrasebook
from coolhunter_api.application.ports import (
    ClassifierFailed,
    Clock,
    ColourStudy,
    ColourStudyStore,
    FaceAnalyser,
    IntentClassifier,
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


async def read_selfie(
    inbox: SelfieInbox, analyser: FaceAnalyser, pathname: str, owner: str
) -> ColourReadout:
    """Take the selfie from the inbox (which deletes it) and measure it.

    Raises NoFaceFound, TooDark, InvalidPhoto or PhotoTooLarge for a photo it
    cannot read; an outside failure (UpstreamError) propagates.
    """
    image = await inbox.take(pathname, owner)
    return measure(await analyser.analyse(image))


def _retake(error: Exception) -> str:
    return next(text for kind, text in RETAKE.items() if isinstance(error, kind))


# what every step lets the user do besides answering it
_ANY_STEP: dict[str, str] = {
    "cancel": "wants to stop the colour study",
    "restart": "wants to start the colour study over",
    "help": "asks what the assistant can do or how this works",
    "forget": "wants their data deleted",
}
_JEWELLERY: dict[str, Jewellery] = {
    "gold": "gold",
    "silver": "silver",
    "both": "both",
    "unsure": "unsure",
}
_TAN: dict[str, Tan] = {
    "tans": "tans",
    "burns": "burns",
    "both": "both",
    "unsure": "unsure",
}

# the intents a reply may express at each step, each with a one-line description
INTENTS: Mapping[StudyStep, Mapping[str, str]] = {
    "awaiting_selfie": _ANY_STEP,
    "q_jewellery": {
        "gold": "gold jewellery suits them better",
        "silver": "silver jewellery suits them better",
        "both": "gold and silver suit them both",
        "unsure": "they are not sure which suits them",
    }
    | _ANY_STEP,
    "q_tan": {
        "tans": "they tan in the sun",
        "burns": "they burn in the sun",
        "both": "they burn and tan, or burn then tan",
        "unsure": "they are not sure whether they tan or burn",
    }
    | _ANY_STEP,
    "playback": {
        "yes": "the colour reading sounds right",
        "no": "the colour reading doesn't sound right",
        "retake": "wants to take a new selfie",
        "adjust": "wants to change their answers",
        "unsure": "they are not sure the colour reading is right",
    }
    | _ANY_STEP,
}


def playback_text(
    season: Season, balanced_by: Balance, hair_source: HairSource = "hair"
) -> str:
    """'Soft Autumn: olive, rust, warm teal, sage. Right?'"""
    colours = ", ".join(PALETTES[season][:PLAYBACK_COLOURS])
    line = f"{season}: {colours}. Right?"
    if hair_source == "eyebrows":
        line = "Your hair didn't show, so I read its colour from your eyebrows. " + line
    if balanced_by == "gray_world":
        return "I couldn't see the white paper, so this is a rougher read. " + line
    return line


def _playback(season: Season, readout: ColourReadout) -> str:
    return playback_text(season, readout.balanced_by, readout.hair_source)


def _question(study: ColourStudy) -> str:
    """The line the study last asked at its step, as written."""
    match study.step:
        case "q_jewellery":
            return ASK_JEWELLERY
        case "q_tan":
            return ASK_TAN
        case "playback" if study.retake_offered:
            return OFFER_RETAKE
        case "playback":
            assert study.season is not None and study.readout is not None
            return _playback(study.season, study.readout)
        case _:
            return ASK_SELFIE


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


# what the IntentClassifier asks of a colour study request when a Season is saved
REDO_STUDY = (
    "Does the user clearly ask to do the colour study again or redo their colours?"
)


def _already_line(season: Season) -> str:
    colours = ", ".join(PALETTES[season][:PLAYBACK_COLOURS])
    return (
        f"You're a {season} already, so colours like {colours} come first when we "
        "shop. If you'd like to redo the colour study, just say so."
    )


class ColourStudyFlow:
    def __init__(
        self,
        studies: ColourStudyStore,
        profiles: ProfileStore,
        inbox: SelfieInbox,
        analyser: FaceAnalyser,
        clock: Clock,
        classifier: IntentClassifier,
        phrases: Phrasebook = AS_WRITTEN,
    ) -> None:
        self._studies = studies
        self._profiles = profiles
        self._inbox = inbox
        self._analyser = analyser
        self._clock = clock
        self._classifier = classifier
        self._say = phrases.say

    async def start(self, user_key: str) -> StudyTurn:
        """Start, or start over: ask for a selfie and wait for it."""
        await self._await_selfie(user_key)
        return StudyTurn(text=self._say(ASK_SELFIE), step="awaiting_selfie")

    async def begin(self, user_key: str, text: str) -> StudyTurn:
        """A message asked for the study and none is going on.

        With no Season saved it starts. With one saved, only a clear request to
        redo it starts over: the Router can read "nice, what else?" right after a
        confirmation as a study request, and a new selfie request then loops. A
        no, an unclear reply or a failed classifier keeps the Season.
        """
        profile = await self._profiles.load(user_key)
        if profile.colour is None:
            return await self.start(user_key)
        try:
            redo = await self._classifier.confirm(REDO_STUDY, text)
        except ClassifierFailed:
            redo = None
        if redo is True:
            return await self.start(user_key)
        return StudyTurn(text=_already_line(profile.colour.season), step=None)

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
            readout = await read_selfie(self._inbox, self._analyser, pathname, owner)
        except (NoFaceFound, TooDark, InvalidPhoto, PhotoTooLarge) as error:
            await self._await_selfie(user_key)
            return StudyTurn(text=self._say(_retake(error)), step="awaiting_selfie")
        study = ColourStudy(
            step="q_jewellery", readout=readout, updated_at=self._clock.now()
        )
        await self._studies.save(user_key, study)
        return StudyTurn(
            text=f"{self._say(MEASURED)} {self._say(ASK_JEWELLERY)}",
            step="q_jewellery",
        )

    async def classify(self, user_key: str, text: str) -> str | None:
        """The intent (a key of INTENTS[step]) a text message expresses, or None.

        None when no study is going on, or the classifier is unsure or down.
        The question sent is the step's line as written, not a rewording.
        """
        study = await self._studies.load(user_key)
        if study is None or study.step not in INTENTS:
            return None
        try:
            return await self._classifier.choose(
                _question(study), text, INTENTS[study.step]
            )
        except ClassifierFailed:
            # the gateway adapter logged why; the reply reads as not caught
            return None

    async def answer(self, user_key: str, label: str | None) -> StudyTurn:
        """Act on the intent `classify` read from a text message (None: not caught)."""
        study = await self._studies.load(user_key)
        if study is None:
            return StudyTurn(text=self._say(NO_STUDY), step=None)
        if label == "cancel":
            return await self.cancel(user_key)
        if label == "restart":
            return await self.start(user_key)
        if study.step == "awaiting_selfie":
            return StudyTurn(
                text=f"{self._say(STILL_NEED_SELFIE)} {self._say(ASK_SELFIE)}",
                step="awaiting_selfie",
            )
        if study.step == "q_jewellery":
            return await self._jewellery_answer(user_key, study, label)
        if study.step == "q_tan":
            return await self._tan_answer(user_key, study, label)
        return await self._playback_answer(user_key, study, label)

    async def _await_selfie(self, user_key: str) -> None:
        study = ColourStudy(step="awaiting_selfie", updated_at=self._clock.now())
        await self._studies.save(user_key, study)

    async def _save(self, user_key: str, study: ColourStudy, **changes: object) -> None:
        data = study.model_dump() | changes | {"updated_at": self._clock.now()}
        await self._studies.save(user_key, ColourStudy.model_validate(data))

    async def _jewellery_answer(
        self, user_key: str, study: ColourStudy, label: str | None
    ) -> StudyTurn:
        jewellery = _JEWELLERY.get(label or "")
        if jewellery is None:
            return StudyTurn(
                text=f"{self._say(NOT_CAUGHT)} {self._say(ASK_JEWELLERY)}",
                step="q_jewellery",
            )
        answers = study.answers.model_copy(update={"jewellery": jewellery})
        await self._save(user_key, study, step="q_tan", answers=answers.model_dump())
        return StudyTurn(text=self._say(ASK_TAN), step="q_tan")

    async def _tan_answer(
        self, user_key: str, study: ColourStudy, label: str | None
    ) -> StudyTurn:
        tan = _TAN.get(label or "")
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
        self, user_key: str, study: ColourStudy, label: str | None
    ) -> StudyTurn:
        if label == "retake":
            return await self.start(user_key)
        if label == "adjust":
            await self._save(
                user_key,
                study,
                step="q_jewellery",
                answers=StudyAnswers().model_dump(),
                season=None,
                retake_offered=False,
            )
            return StudyTurn(text=self._say(ASK_JEWELLERY), step="q_jewellery")
        if label in ("no", "unsure"):
            await self._save(user_key, study, retake_offered=True)
            return StudyTurn(text=self._say(OFFER_RETAKE), step="playback")
        if label == "yes":
            return await self._confirm(user_key, study)
        assert study.readout is not None and study.season is not None
        # the playback line is asked again
        await self._save(user_key, study, retake_offered=False)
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
