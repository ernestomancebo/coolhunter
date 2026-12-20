import asyncio

import pytest
from coolhunter_api.application.style_quiz import StyleQuiz
from coolhunter_api.domain.profile import GenderFact, Profile
from coolhunter_api.domain.style_quiz import QUIZ, Answer, score_answers
from coolhunter_api.platform.errors import InvalidStyleQuiz
from coolhunter_api.testing import NOW, USER, FakeClock, InMemoryProfileStore

REQUIRED = ("appearance", "outfit", "silhouette", "details")


def _answers(slug: str, *extra: Answer) -> tuple[Answer, ...]:
    base = tuple(Answer(question_id=q, option_ids=(f"{q}.{slug}",)) for q in REQUIRED)
    return (*base, *extra)


class Rig:
    def __init__(self, profile=None):
        self.profiles = InMemoryProfileStore()
        self.clock = FakeClock(NOW)
        if profile is not None:
            asyncio.run(self.profiles.save(USER, profile))
            self.profiles.saves.clear()
        self.quiz = StyleQuiz(self.profiles, self.clock)

    def stored(self) -> Profile:
        return asyncio.run(self.profiles.load(USER))

    def confirm(self, answers):
        return asyncio.run(self.quiz.confirm(USER, answers))

    def clear(self):
        return asyncio.run(self.quiz.clear(USER))


def test_definition_is_the_quiz():
    assert Rig().quiz.definition() is QUIZ


def test_preview_scores_without_saving():
    rig = Rig()
    result = rig.quiz.preview(_answers("sporty"))
    assert result == score_answers(_answers("sporty"))
    assert rig.profiles.saves == []


def test_confirm_saves_the_fact_with_the_clock_time_and_returns_the_view():
    rig = Rig()
    answers = _answers("classic")
    view = rig.confirm(answers)
    fact = rig.stored().personal_style
    assert fact is not None
    assert fact.confirmed_at == NOW
    assert fact.answers == answers
    assert fact.version == QUIZ.version
    assert len(rig.profiles.saves) == 1
    result = score_answers(answers)
    assert view.version == QUIZ.version
    assert view.confirmed_at == NOW
    assert view.affinities == result.affinities
    assert view.primary == result.primary
    assert view.secondary == result.secondary
    assert view.liked == result.liked
    assert view.avoided == result.avoided


def test_confirm_replaces_the_previous_result_in_one_save():
    rig = Rig()
    rig.confirm(_answers("classic"))
    assert len(rig.profiles.saves) == 1
    rig.clock.advance(60)
    view = rig.confirm(_answers("dramatic"))
    assert len(rig.profiles.saves) == 2
    assert view.primary == ("dramatic",)
    assert rig.stored().personal_style.result.primary == ("dramatic",)


def test_an_invalid_confirm_saves_nothing_and_keeps_the_old_result():
    rig = Rig()
    rig.confirm(_answers("classic"))
    before = rig.stored().personal_style
    saves = len(rig.profiles.saves)
    with pytest.raises(InvalidStyleQuiz):
        rig.confirm(_answers("dramatic")[:3])
    assert len(rig.profiles.saves) == saves
    assert rig.stored().personal_style == before


def test_confirm_keeps_every_other_fact():
    gender = GenderFact(value="female", confirmed_at=NOW)
    rig = Rig(Profile(gender=gender))
    rig.confirm(_answers("elegant"))
    stored = rig.stored()
    assert stored.gender == gender
    assert stored.personal_style is not None


def test_clear_removes_only_the_style():
    gender = GenderFact(value="female", confirmed_at=NOW)
    rig = Rig(Profile(gender=gender))
    rig.confirm(_answers("elegant"))
    rig.profiles.saves.clear()
    rig.clear()
    assert len(rig.profiles.saves) == 1
    stored = rig.stored()
    assert stored.personal_style is None
    assert stored.gender == gender


def test_clear_on_an_empty_profile_is_a_no_op():
    rig = Rig()
    rig.clear()
    assert rig.profiles.saves == []
