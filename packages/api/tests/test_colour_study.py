import asyncio
from datetime import UTC, datetime

import pytest
from coolhunter_api.application.colour_study import (
    ASK_JEWELLERY,
    ASK_SELFIE,
    ASK_TAN,
    ColourStudyFlow,
    playback_text,
)
from coolhunter_api.application.ports import ColourStudy
from coolhunter_api.domain.colour import (
    RegionSamples,
    StudyAnswers,
    measure,
    season_from,
)
from coolhunter_api.domain.profile import PALETTES, Profile, Season
from coolhunter_api.platform.errors import (
    InvalidPhoto,
    NoFaceFound,
    TooDark,
    UpstreamError,
)
from coolhunter_api.testing import (
    FakeClock,
    FakeFaceAnalyser,
    FakeSelfieInbox,
    InMemoryColourStudyStore,
    InMemoryProfileStore,
)
from pydantic import ValidationError

NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)
USER = "user-key-1"
OWNER = "user_2abc"
SELFIE = f"selfies/{OWNER}/0b7c.jpg"
SAMPLES = RegionSamples(
    skin=(0.87, 0.70, 0.58),
    hair=(0.25, 0.17, 0.12),
    iris=(0.35, 0.28, 0.20),
    image_mean=(0.5, 0.5, 0.5),
    paper=(0.95, 0.95, 0.95),
)


class Rig:
    def __init__(self, analyser=None, inbox=None):
        self.studies = InMemoryColourStudyStore()
        self.profiles = InMemoryProfileStore()
        self.inbox = inbox or FakeSelfieInbox()
        self.analyser = analyser or FakeFaceAnalyser(SAMPLES)
        self.flow = ColourStudyFlow(
            self.studies, self.profiles, self.inbox, self.analyser, FakeClock(NOW)
        )

    def run(self, coro):
        return asyncio.run(coro)

    def study(self):
        return self.run(self.studies.load(USER))

    def start(self):
        return self.run(self.flow.start(USER))

    def selfie(self, pathname=SELFIE):
        return self.run(self.flow.selfie(USER, pathname, OWNER))

    def answer(self, text):
        return self.run(self.flow.answer(USER, text))

    def to_playback(self, jewellery="gold", tan="tan"):
        self.start()
        self.selfie()
        self.answer(jewellery)
        return self.answer(tan)


def _season(jewellery="gold", tan="tans"):
    return season_from(measure(SAMPLES), StudyAnswers(jewellery=jewellery, tan=tan))


# --- the stored study


def test_a_stored_study_holds_a_readout_only_after_the_selfie():
    readout = measure(SAMPLES)
    with pytest.raises(ValidationError):
        ColourStudy(step="q_jewellery", updated_at=NOW)
    with pytest.raises(ValidationError):
        ColourStudy(step="awaiting_selfie", readout=readout, updated_at=NOW)
    with pytest.raises(ValidationError):
        ColourStudy(step="playback", readout=readout, updated_at=NOW)
    with pytest.raises(ValidationError):
        ColourStudy(
            step="confirmed", readout=readout, season=Season.SOFT_AUTUMN, updated_at=NOW
        )
    assert "image" not in ColourStudy.model_fields
    assert "bytes" not in str(ColourStudy.model_json_schema())


# --- start


def test_start_asks_for_a_selfie_and_waits_for_it():
    rig = Rig()
    turn = rig.start()
    assert turn.step == "awaiting_selfie"
    assert turn.text == ASK_SELFIE
    assert "white paper" in ASK_SELFIE and "daylight" in ASK_SELFIE
    assert rig.study() == ColourStudy(step="awaiting_selfie", updated_at=NOW)


# --- selfie


def test_selfie_is_taken_deleted_measured_and_only_the_readout_kept():
    rig = Rig()
    rig.start()
    turn = rig.selfie()

    assert rig.inbox.takes == [(SELFIE, OWNER)]
    assert rig.inbox.deleted == [SELFIE]
    assert rig.analyser.calls == [rig.inbox.content]
    assert turn.step == "q_jewellery"
    assert turn.text.endswith(ASK_JEWELLERY)
    assert "deleted" in turn.text
    study = rig.study()
    assert study.step == "q_jewellery"
    assert study.readout == measure(SAMPLES)
    assert study.answers == StudyAnswers()
    dumped = study.model_dump_json()
    assert rig.inbox.content.decode() not in dumped


def test_selfie_without_a_started_study_still_works():
    rig = Rig()
    assert rig.selfie().step == "q_jewellery"
    assert rig.inbox.deleted == [SELFIE]


def test_a_new_selfie_mid_study_starts_the_questions_again():
    rig = Rig()
    rig.to_playback()
    turn = rig.selfie()
    assert turn.step == "q_jewellery"
    assert rig.study().answers == StudyAnswers()
    assert rig.study().season is None
    assert rig.inbox.deleted == [SELFIE, SELFIE]


@pytest.mark.parametrize(
    ("error", "words"),
    [
        (NoFaceFound("none"), "couldn't find a face"),
        (TooDark("dark"), "too dark"),
        (InvalidPhoto("bad"), "couldn't open"),
    ],
)
def test_analyser_errors_ask_for_a_retake_and_the_selfie_is_still_deleted(error, words):
    rig = Rig(analyser=FakeFaceAnalyser(error=error))
    rig.start()
    turn = rig.selfie()
    assert turn.step == "awaiting_selfie"
    assert words in turn.text
    assert rig.inbox.deleted == [SELFIE]
    assert rig.study() == ColourStudy(step="awaiting_selfie", updated_at=NOW)


def test_a_failed_read_still_deletes_the_selfie():
    rig = Rig(inbox=FakeSelfieInbox(error=InvalidPhoto("not an image")))
    rig.start()
    turn = rig.selfie()
    assert turn.step == "awaiting_selfie"
    assert rig.inbox.deleted == [SELFIE]
    assert rig.analyser.calls == []


def test_an_upstream_failure_propagates_after_the_selfie_is_deleted():
    rig = Rig(inbox=FakeSelfieInbox(error=UpstreamError("blob down")))
    rig.start()
    with pytest.raises(UpstreamError):
        rig.selfie()
    assert rig.inbox.deleted == [SELFIE]
    assert rig.study().step == "awaiting_selfie"


def test_an_unexpected_analyser_crash_still_leaves_the_selfie_deleted():
    rig = Rig(analyser=FakeFaceAnalyser(error=RuntimeError("boom")))
    rig.start()
    with pytest.raises(RuntimeError):
        rig.selfie()
    assert rig.inbox.deleted == [SELFIE]
    assert rig.study().step == "awaiting_selfie"


def test_an_unreadable_playback_answer_plays_it_back_again():
    rig = Rig()
    turn = rig.to_playback()
    again = rig.answer("hmm")
    assert again.step == "playback"
    assert again.text == f"Sorry, I didn't catch that. {turn.text}"
    assert again.palette == turn.palette


def test_a_selfie_outside_the_owner_prefix_is_refused_and_not_deleted():
    rig = Rig()
    rig.start()
    turn = rig.selfie("selfies/someone_else/0b7c.jpg")
    assert turn.step == "awaiting_selfie"
    assert rig.inbox.deleted == []
    assert rig.analyser.calls == []


# --- the two questions


@pytest.mark.parametrize(
    ("text", "jewellery"),
    [
        ("Gold, definitely", "gold"),
        ("silver", "silver"),
        ("both look fine", "both"),
        ("gold and silver", "both"),
        ("not sure", "unsure"),
        ("I don't know", "unsure"),
    ],
)
def test_the_jewellery_answer_moves_to_the_tan_question(text, jewellery):
    rig = Rig()
    rig.start()
    rig.selfie()
    turn = rig.answer(text)
    assert turn.step == "q_tan"
    assert turn.text == ASK_TAN
    assert rig.study().answers.jewellery == jewellery


@pytest.mark.parametrize(
    ("text", "tan"),
    [
        ("I tan easily", "tans"),
        ("I burn", "burns"),
        ("burn then tan", "both"),
        ("no idea", "unsure"),
    ],
)
def test_the_tan_answer_plays_the_season_back(text, tan):
    rig = Rig()
    rig.start()
    rig.selfie()
    rig.answer("silver")
    turn = rig.answer(text)
    season = _season("silver", tan)
    assert turn.step == "playback"
    assert turn.season is season
    assert turn.palette == PALETTES[season]
    assert turn.text == playback_text(season, "paper")
    study = rig.study()
    assert (study.step, study.season, study.answers.tan) == ("playback", season, tan)


def test_an_answer_it_cannot_read_repeats_the_question():
    rig = Rig()
    rig.start()
    rig.selfie()
    turn = rig.answer("purple")
    assert turn.step == "q_jewellery"
    assert turn.text.endswith(ASK_JEWELLERY)
    assert turn.text.startswith("Sorry")
    rig.answer("gold")
    turn = rig.answer("what?")
    assert turn.step == "q_tan"
    assert turn.text.endswith(ASK_TAN)


def test_text_while_waiting_for_the_selfie_asks_for_it_again():
    rig = Rig()
    rig.start()
    turn = rig.answer("gold")
    assert turn.step == "awaiting_selfie"
    assert ASK_SELFIE in turn.text


def test_an_answer_with_no_study_says_so():
    rig = Rig()
    turn = rig.answer("yes")
    assert turn.step is None
    assert rig.study() is None


# --- playback


def test_playback_text_names_the_season_and_four_colours():
    assert (
        playback_text(Season.SOFT_AUTUMN, "paper")
        == "Soft Autumn: olive, camel, rust, warm teal. Right?"
    )
    rough = playback_text(Season.SOFT_AUTUMN, "gray_world")
    assert rough.endswith("Soft Autumn: olive, camel, rust, warm teal. Right?")
    assert "white paper" in rough


def test_playback_says_when_the_hair_colour_came_from_the_eyebrows():
    line = "Soft Autumn: olive, camel, rust, warm teal. Right?"
    assert playback_text(Season.SOFT_AUTUMN, "paper", "hair") == line
    brows = playback_text(Season.SOFT_AUTUMN, "paper", "eyebrows")
    assert brows.endswith(line)
    assert "eyebrows" in brows and brows.count(".") == line.count(".") + 1
    rough = playback_text(Season.SOFT_AUTUMN, "gray_world", "eyebrows")
    assert "white paper" in rough and "eyebrows" in rough and rough.endswith(line)


def test_a_study_read_from_the_eyebrows_says_so_at_playback():
    samples = SAMPLES.model_copy(update={"hair_source": "eyebrows"})
    rig = Rig(analyser=FakeFaceAnalyser(samples))
    turn = rig.to_playback()
    assert turn.step == "playback"
    assert "eyebrows" in turn.text
    assert rig.study().readout.hair_source == "eyebrows"


@pytest.mark.parametrize("text", ["yes", "Yes, that's right", "yep", "correct!"])
def test_yes_saves_season_and_palette_and_clears_the_study(text):
    rig = Rig()
    rig.run(rig.profiles.save(USER, Profile()))
    rig.to_playback()
    season = _season()
    turn = rig.answer(text)

    assert turn.step == "confirmed"
    assert turn.season is season
    assert turn.palette == PALETTES[season]
    assert str(season) in turn.text
    profile = rig.run(rig.profiles.load(USER))
    assert profile.colour.season is season
    assert profile.colour.palette == PALETTES[season]
    assert profile.colour.confirmed_at == NOW
    assert rig.study() is None


@pytest.mark.parametrize(
    "text", ["no", "not really", "No, that's not right", "not sure"]
)
def test_no_offers_a_retake_or_adjusting_the_answers(text):
    rig = Rig()
    rig.to_playback()
    turn = rig.answer(text)
    assert turn.step == "playback"
    assert "retake" in turn.text and "adjust" in turn.text
    assert rig.run(rig.profiles.load(USER)).colour is None
    assert rig.study().step == "playback"


def test_retake_waits_for_a_new_selfie_and_drops_the_readout():
    rig = Rig()
    rig.to_playback()
    rig.answer("no")
    turn = rig.answer("retake")
    assert turn.step == "awaiting_selfie"
    assert turn.text == ASK_SELFIE
    assert rig.study() == ColourStudy(step="awaiting_selfie", updated_at=NOW)


def test_adjust_keeps_the_readout_and_asks_again():
    rig = Rig()
    rig.to_playback()
    readout = rig.study().readout
    turn = rig.answer("adjust my answers")
    assert turn.step == "q_jewellery"
    assert turn.text == ASK_JEWELLERY
    study = rig.study()
    assert study.readout == readout
    assert study.answers == StudyAnswers()
    rig.answer("silver")
    assert rig.answer("burn").season is _season("silver", "burns")


# --- cancel and restart


def test_cancel_drops_the_study_at_any_step():
    rig = Rig()
    rig.to_playback()
    turn = rig.answer("cancel")
    assert turn.step is None
    assert rig.study() is None
    assert rig.run(rig.profiles.load(USER)).colour is None

    rig.start()
    assert rig.run(rig.flow.cancel(USER)).step is None
    assert rig.study() is None


def test_restart_goes_back_to_the_selfie():
    rig = Rig()
    rig.start()
    rig.selfie()
    turn = rig.answer("start over")
    assert turn.step == "awaiting_selfie"
    assert rig.study() == ColourStudy(step="awaiting_selfie", updated_at=NOW)


def test_start_mid_study_restarts_it():
    rig = Rig()
    rig.to_playback()
    assert rig.start().step == "awaiting_selfie"
    assert rig.study().readout is None
