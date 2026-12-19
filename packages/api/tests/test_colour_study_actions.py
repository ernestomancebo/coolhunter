import asyncio
from datetime import UTC, datetime

import pytest
from coolhunter_api.application.colour_study import ColourStudyFlow
from coolhunter_api.application.colour_study_actions import ColourStudyActions
from coolhunter_api.domain.colour import RegionSamples
from coolhunter_api.domain.profile import (
    NEUTRALS,
    PALETTES,
    ColourFact,
    Profile,
    Season,
)
from coolhunter_api.platform.errors import InvalidPhoto, StudyNotReady, TooDark
from coolhunter_api.testing import (
    FakeClock,
    FakeFaceAnalyser,
    FakeSelfieInbox,
    InMemoryColourStudyStore,
    InMemoryProfileStore,
    ScriptedClassifier,
)

NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)
USER = "user-key-1"
OWNER = "user_2abc"
SELFIE = f"selfies/{OWNER}/0b7c.jpg"
PAPER = RegionSamples(
    skin=(0.87, 0.70, 0.58),
    hair=(0.25, 0.17, 0.12),
    iris=(0.35, 0.28, 0.20),
    image_mean=(0.5, 0.5, 0.5),
    paper=(0.95, 0.95, 0.95),
)
NO_PAPER = PAPER.model_copy(update={"paper": None})


class Rig:
    def __init__(self, analyser=None, inbox=None):
        self.studies = InMemoryColourStudyStore()
        self.profiles = InMemoryProfileStore()
        self.inbox = inbox or FakeSelfieInbox()
        self.analyser = analyser or FakeFaceAnalyser(PAPER)
        clock = FakeClock(NOW)
        self.actions = ColourStudyActions(
            self.studies, self.profiles, self.inbox, self.analyser, clock
        )
        self.chat = ColourStudyFlow(
            self.studies,
            self.profiles,
            self.inbox,
            self.analyser,
            clock,
            ScriptedClassifier(),
        )

    def run(self, coro):
        return asyncio.run(coro)

    def study(self):
        return self.run(self.studies.load(USER))

    def profile(self):
        return self.run(self.profiles.load(USER))

    def to_playback(self):
        self.run(self.actions.start(USER))
        self.run(self.actions.selfie(USER, SELFIE, OWNER))
        return self.run(self.actions.answer(USER, "gold", "tans"))


def test_start_replaces_a_study_the_chat_began():
    rig = Rig()
    rig.run(rig.chat.start(USER))
    rig.run(rig.chat.selfie(USER, SELFIE, OWNER))
    assert rig.study().step == "q_jewellery"
    state = rig.run(rig.actions.start(USER))
    assert state.step == "awaiting_selfie"
    assert rig.study().step == "awaiting_selfie"
    assert rig.study().readout is None


def test_selfie_measures_and_waits_for_answers():
    rig = Rig()
    rig.run(rig.actions.start(USER))
    state = rig.run(rig.actions.selfie(USER, SELFIE, OWNER))
    assert state.step == "q_jewellery"
    assert state.season is None
    assert rig.study().readout is not None
    assert rig.inbox.deleted == [SELFIE]


def test_a_dark_photo_raises_too_dark_and_the_study_awaits_a_new_selfie():
    rig = Rig(analyser=FakeFaceAnalyser(PAPER, error=TooDark("dark")))
    rig.run(rig.actions.start(USER))
    with pytest.raises(TooDark):
        rig.run(rig.actions.selfie(USER, SELFIE, OWNER))
    assert rig.study().step == "awaiting_selfie"
    assert rig.study().readout is None
    assert rig.inbox.deleted == [SELFIE]


def test_a_selfie_of_another_user_is_invalid_and_deletes_nothing():
    rig = Rig()
    rig.run(rig.actions.start(USER))
    with pytest.raises(InvalidPhoto):
        rig.run(rig.actions.selfie(USER, "selfies/user_2bob/1.jpg", OWNER))
    assert rig.inbox.deleted == []
    assert rig.study().step == "awaiting_selfie"


def test_answers_give_a_season_with_palette_and_neutrals():
    state = Rig().to_playback()
    assert state.step == "playback"
    assert isinstance(state.season, Season)
    assert state.palette == PALETTES[state.season]
    assert state.neutrals == NEUTRALS[state.season]
    assert state.confirmed is False


def test_answers_before_a_selfie_are_study_not_ready():
    rig = Rig()
    with pytest.raises(StudyNotReady):
        rig.run(rig.actions.answer(USER, "gold", "tans"))
    rig.run(rig.actions.start(USER))
    with pytest.raises(StudyNotReady):
        rig.run(rig.actions.answer(USER, "gold", "tans"))


def test_a_missing_white_reference_is_reported():
    rig = Rig(analyser=FakeFaceAnalyser(NO_PAPER))
    assert rig.to_playback().white_reference is False
    assert Rig().to_playback().white_reference is True


def test_state_with_no_study_is_empty():
    state = Rig().run(Rig().actions.state(USER))
    assert state.step is None
    assert state.white_reference is None
    assert state.palette == ()


def test_confirm_saves_the_season_and_clears_the_study():
    rig = Rig()
    season = rig.to_playback().season
    state = rig.run(rig.actions.confirm(USER))
    assert state.confirmed is True
    assert state.step == "confirmed"
    assert state.season == season
    assert rig.profile().colour == ColourFact(season=season, confirmed_at=NOW)
    assert rig.study() is None


def test_confirm_with_no_study_is_study_not_ready_and_changes_nothing():
    rig = Rig()
    with pytest.raises(StudyNotReady):
        rig.run(rig.actions.confirm(USER))
    assert rig.profile() == Profile()
    assert rig.study() is None


def test_confirm_before_playback_is_study_not_ready():
    rig = Rig()
    rig.run(rig.actions.start(USER))
    rig.run(rig.actions.selfie(USER, SELFIE, OWNER))
    with pytest.raises(StudyNotReady):
        rig.run(rig.actions.confirm(USER))
    assert rig.profile().colour is None
    assert rig.study().step == "q_jewellery"


def test_discard_leaves_the_profile_alone():
    rig = Rig()
    before = Profile().set(ColourFact(season=Season.WARM_AUTUMN, confirmed_at=NOW), NOW)
    rig.run(rig.profiles.save(USER, before))
    rig.to_playback()
    assert rig.run(rig.actions.discard(USER)) is None
    assert rig.study() is None
    assert rig.profile() == before
