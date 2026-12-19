import asyncio
from datetime import UTC, datetime

import pytest
from coolhunter_api.application.colour_study import (
    ASK_JEWELLERY,
    ASK_SELFIE,
    ASK_TAN,
    NOT_CAUGHT,
    OFFER_RETAKE,
    REDO_STUDY,
    STILL_NEED_SELFIE,
    ColourStudyFlow,
    playback_text,
)
from coolhunter_api.application.ports import ClassifierFailed, ColourStudy
from coolhunter_api.domain.colour import (
    RegionSamples,
    StudyAnswers,
    measure,
    season_from,
)
from coolhunter_api.domain.profile import PALETTES, ColourFact, Profile, Season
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
    ScriptedClassifier,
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
    def __init__(self, analyser=None, inbox=None, classifier=None):
        self.studies = InMemoryColourStudyStore()
        self.profiles = InMemoryProfileStore()
        self.inbox = inbox or FakeSelfieInbox()
        self.analyser = analyser or FakeFaceAnalyser(SAMPLES)
        self.classifier = classifier or ScriptedClassifier()
        self.flow = ColourStudyFlow(
            self.studies,
            self.profiles,
            self.inbox,
            self.analyser,
            FakeClock(NOW),
            self.classifier,
        )

    def run(self, coro):
        return asyncio.run(coro)

    def study(self):
        return self.run(self.studies.load(USER))

    def start(self):
        return self.run(self.flow.start(USER))

    def selfie(self, pathname=SELFIE):
        return self.run(self.flow.selfie(USER, pathname, OWNER))

    def begin(self, text):
        return self.run(self.flow.begin(USER, text))

    def save_season(self, season=Season.WARM_AUTUMN):
        profile = Profile().set(ColourFact(season=season, confirmed_at=NOW), NOW)
        self.run(self.profiles.save(USER, profile))

    def answer(self, label):
        return self.run(self.flow.answer(USER, label))

    def classify(self, text):
        return self.run(self.flow.classify(USER, text))

    def to_playback(self, jewellery="gold", tan="tans"):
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


# --- begin: a message asked for the study and none is going on


def test_begin_without_a_season_starts_and_asks_nothing():
    rig = Rig()
    turn = rig.begin("find my colours")
    assert turn.step == "awaiting_selfie"
    assert turn.text == ASK_SELFIE
    assert rig.classifier.calls == []


def test_begin_with_a_season_saved_keeps_it_unless_asked_to_redo():
    # "nice, what else?" right after confirming read as a colour study request
    rig = Rig(classifier=ScriptedClassifier(confirms=[None]))
    rig.save_season()
    turn = rig.begin("nice, what else?")
    assert turn.step is None
    assert rig.study() is None
    assert "Warm Autumn already" in turn.text
    assert "redo" in turn.text
    assert rig.classifier.calls == [("confirm", REDO_STUDY, "nice, what else?", None)]
    assert rig.run(rig.profiles.load(USER)).colour.season == Season.WARM_AUTUMN


def test_begin_with_a_season_saved_starts_over_on_a_clear_redo():
    rig = Rig(classifier=ScriptedClassifier(confirms=[True]))
    rig.save_season()
    turn = rig.begin("let's redo my colours")
    assert turn.step == "awaiting_selfie"
    assert turn.text == ASK_SELFIE


@pytest.mark.parametrize(
    "classifier",
    [
        ScriptedClassifier(confirms=[False]),
        ScriptedClassifier(error=ClassifierFailed("down")),
    ],
)
def test_begin_keeps_the_season_on_a_no_or_a_failed_classifier(classifier):
    rig = Rig(classifier=classifier)
    rig.save_season()
    turn = rig.begin("colours?")
    assert turn.step is None
    assert rig.study() is None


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
    again = rig.answer(None)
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


# --- reading a reply with the classifier

SHARED = ("cancel", "restart", "help", "forget")


def test_classify_asks_about_the_selfie_while_waiting_for_it():
    rig = Rig(classifier=ScriptedClassifier(["cancel"]))
    rig.start()
    assert rig.classify("stop this") == "cancel"
    [(kind, question, reply, intents)] = rig.classifier.calls
    assert (kind, question, reply) == ("choose", ASK_SELFIE, "stop this")
    assert tuple(intents) == SHARED


def test_classify_sends_the_question_the_step_asked_and_its_intents():
    rig = Rig(classifier=ScriptedClassifier(["gold", "tans", "yes"]))
    rig.start()
    rig.selfie()
    assert rig.classify("gold, definitely") == "gold"
    rig.answer("gold")
    assert rig.classify("I tan easily") == "tans"
    playback = rig.answer("tans")
    assert rig.classify("yes, that's me") == "yes"

    asked = [
        (question, tuple(intents)) for _, question, _, intents in rig.classifier.calls
    ]
    assert asked == [
        (ASK_JEWELLERY, ("gold", "silver", "both", "unsure", *SHARED)),
        (ASK_TAN, ("tans", "burns", "both", "unsure", *SHARED)),
        (playback.text, ("yes", "no", "retake", "adjust", "unsure", *SHARED)),
    ]
    for _, _, _, intents in rig.classifier.calls:
        assert all(description for description in intents.values())


def test_classify_asks_the_written_playback_line_not_a_rewording():
    samples = SAMPLES.model_copy(update={"hair_source": "eyebrows"})
    rig = Rig(analyser=FakeFaceAnalyser(samples), classifier=ScriptedClassifier())
    rig.to_playback()
    rig.classify("hmm")
    [(_, question, _, _)] = rig.classifier.calls
    assert question == playback_text(_season(), "paper", "eyebrows")


@pytest.mark.parametrize("label", ["no", "unsure"])
def test_classify_after_a_no_at_playback_sends_the_retake_offer(label):
    rig = Rig()
    playback = rig.to_playback()
    rig.answer(label)
    rig.classify("let me redo the answers")
    rig.answer(None)
    rig.classify("hmm")

    asked = [
        (question, tuple(intents)) for _, question, _, intents in rig.classifier.calls
    ]
    intents = ("yes", "no", "retake", "adjust", "unsure", *SHARED)
    # after "Sorry, I didn't catch that." the playback line is asked again
    assert asked == [(OFFER_RETAKE, intents), (playback.text, intents)]


def test_only_a_study_at_playback_can_have_offered_a_retake():
    with pytest.raises(ValidationError):
        ColourStudy(
            step="q_jewellery",
            readout=measure(SAMPLES),
            retake_offered=True,
            updated_at=NOW,
        )


def test_classify_with_no_study_asks_nothing():
    rig = Rig(classifier=ScriptedClassifier(["yes"]))
    assert rig.classify("yes") is None
    assert rig.classifier.calls == []


def test_classify_reads_a_failed_classifier_as_no_answer():
    rig = Rig(classifier=ScriptedClassifier(error=ClassifierFailed("down")))
    rig.start()
    rig.selfie()
    assert rig.classify("gold") is None


# --- the two questions


@pytest.mark.parametrize("jewellery", ["gold", "silver", "both", "unsure"])
def test_the_jewellery_answer_moves_to_the_tan_question(jewellery):
    rig = Rig()
    rig.start()
    rig.selfie()
    turn = rig.answer(jewellery)
    assert turn.step == "q_tan"
    assert turn.text == ASK_TAN
    assert rig.study().answers.jewellery == jewellery


@pytest.mark.parametrize("tan", ["tans", "burns", "both", "unsure"])
def test_the_tan_answer_plays_the_season_back(tan):
    rig = Rig()
    rig.start()
    rig.selfie()
    rig.answer("silver")
    turn = rig.answer(tan)
    season = _season("silver", tan)
    assert turn.step == "playback"
    assert turn.season is season
    assert turn.palette == PALETTES[season]
    assert turn.text == playback_text(season, "paper")
    study = rig.study()
    assert (study.step, study.season, study.answers.tan) == ("playback", season, tan)


@pytest.mark.parametrize("label", [None, "yes", "help"])
def test_an_answer_it_cannot_read_repeats_the_question(label):
    rig = Rig()
    rig.start()
    rig.selfie()
    turn = rig.answer(label)
    assert turn.step == "q_jewellery"
    assert turn.text == f"{NOT_CAUGHT} {ASK_JEWELLERY}"
    rig.answer("gold")
    turn = rig.answer(label)
    assert turn.step == "q_tan"
    assert turn.text == f"{NOT_CAUGHT} {ASK_TAN}"


@pytest.mark.parametrize("label", [None, "gold", "help"])
def test_text_while_waiting_for_the_selfie_asks_for_it_again(label):
    rig = Rig()
    rig.start()
    turn = rig.answer(label)
    assert turn.step == "awaiting_selfie"
    assert turn.text == f"{STILL_NEED_SELFIE} {ASK_SELFIE}"


def test_an_answer_with_no_study_says_so():
    rig = Rig()
    turn = rig.answer("yes")
    assert turn.step is None
    assert rig.study() is None


# --- playback


def test_playback_text_names_the_season_and_four_colours():
    assert (
        playback_text(Season.SOFT_AUTUMN, "paper")
        == "Soft Autumn: muted olive, muted rust, muted teal, sage. Right?"
    )
    rough = playback_text(Season.SOFT_AUTUMN, "gray_world")
    assert rough.endswith(
        "Soft Autumn: muted olive, muted rust, muted teal, sage. Right?"
    )
    assert "white paper" in rough


def test_playback_says_when_the_hair_colour_came_from_the_eyebrows():
    line = "Soft Autumn: muted olive, muted rust, muted teal, sage. Right?"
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


def test_yes_saves_season_and_palette_and_clears_the_study():
    rig = Rig()
    rig.run(rig.profiles.save(USER, Profile()))
    rig.to_playback()
    season = _season()
    turn = rig.answer("yes")

    assert turn.step == "confirmed"
    assert turn.season is season
    assert turn.palette == PALETTES[season]
    assert str(season) in turn.text
    profile = rig.run(rig.profiles.load(USER))
    assert profile.colour.season is season
    assert profile.colour.palette == PALETTES[season]
    assert profile.colour.confirmed_at == NOW
    assert rig.study() is None


@pytest.mark.parametrize("label", ["no", "unsure"])
def test_no_offers_a_retake_or_adjusting_the_answers(label):
    rig = Rig()
    rig.to_playback()
    turn = rig.answer(label)
    assert turn.step == "playback"
    assert turn.text == OFFER_RETAKE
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
    turn = rig.answer("adjust")
    assert turn.step == "q_jewellery"
    assert turn.text == ASK_JEWELLERY
    study = rig.study()
    assert study.readout == readout
    assert study.answers == StudyAnswers()
    rig.answer("silver")
    assert rig.answer("burns").season is _season("silver", "burns")


# --- cancel and restart


@pytest.mark.parametrize(
    "step", ["awaiting_selfie", "q_jewellery", "q_tan", "playback"]
)
def test_cancel_drops_the_study_at_any_step(step):
    rig = Rig()
    _put(rig, step)
    turn = rig.answer("cancel")
    assert turn.step is None
    assert rig.study() is None
    assert rig.run(rig.profiles.load(USER)).colour is None

    rig.start()
    assert rig.run(rig.flow.cancel(USER)).step is None
    assert rig.study() is None


@pytest.mark.parametrize(
    "step", ["awaiting_selfie", "q_jewellery", "q_tan", "playback"]
)
def test_restart_goes_back_to_the_selfie(step):
    rig = Rig()
    _put(rig, step)
    turn = rig.answer("restart")
    assert turn.step == "awaiting_selfie"
    assert turn.text == ASK_SELFIE
    assert rig.study() == ColourStudy(step="awaiting_selfie", updated_at=NOW)


def _put(rig, step):
    rig.start()
    if step == "awaiting_selfie":
        return
    rig.selfie()
    if step in ("q_tan", "playback"):
        rig.answer("gold")
    if step == "playback":
        rig.answer("tans")
    assert rig.study().step == step


def test_start_mid_study_restarts_it():
    rig = Rig()
    rig.to_playback()
    assert rig.start().step == "awaiting_selfie"
    assert rig.study().readout is None
