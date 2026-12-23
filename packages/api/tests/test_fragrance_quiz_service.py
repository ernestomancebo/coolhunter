import asyncio

import pytest
from coolhunter_api.application.fragrance_discovery import FragranceDiscovery
from coolhunter_api.application.fragrance_quiz import FragranceQuiz
from coolhunter_api.domain.fragrance_quiz import (
    FRAGRANCE_QUIZ,
    Favorite,
    FragranceAnswers,
)
from coolhunter_api.domain.profile import GenderFact
from coolhunter_api.platform.errors import (
    FragranceCatalogUnavailable,
    InvalidFragranceQuiz,
)
from coolhunter_api.testing import NOW, USER, FakeClock, InMemoryProfileStore


def answers(**updates):
    return FragranceAnswers(
        **(
            {
                "version": 1,
                "notes": ("citrus",),
                "moods": ("unsure",),
                "impressions": ("unsure",),
                "occasions": ("unsure",),
                "projection": "unsure",
            }
            | updates
        )
    )


class UnavailableCatalog:
    def __init__(self):
        self.calls = 0
        self.on_lookup = None

    async def lookup(self, provider_id, *, label=None):
        self.calls += 1
        if self.on_lookup is not None:
            await self.on_lookup()
        raise FragranceCatalogUnavailable("unavailable")

    async def search(self, *args, **kwargs):
        self.calls += 1
        raise FragranceCatalogUnavailable("unavailable")

    async def similar(self, *args, **kwargs):
        self.calls += 1
        raise FragranceCatalogUnavailable("unavailable")


class Rig:
    def __init__(self):
        self.profiles = InMemoryProfileStore()
        self.clock = FakeClock(NOW)
        self.catalog = UnavailableCatalog()
        self.quiz = FragranceQuiz(
            self.profiles, self.clock, FragranceDiscovery(self.catalog)
        )

    def confirm(self, selected):
        return asyncio.run(self.quiz.confirm(USER, selected))

    def stored(self):
        return asyncio.run(self.profiles.load(USER))


def test_definition_and_preview_do_not_save():
    rig = Rig()
    assert rig.quiz.definition() == FRAGRANCE_QUIZ
    preview = asyncio.run(rig.quiz.preview(answers()))
    assert preview.preferences.title == "Fresh"
    assert preview.availability == "unavailable"
    assert rig.profiles.saves == []


def test_confirm_replaces_fact_and_retains_unresolved_favourite():
    rig = Rig()
    favorite = Favorite(provider_id="missing", label="Missing perfume")
    first = rig.confirm(answers(favourites=(favorite,)))
    assert first.preferences.answers.favourites == (favorite,)
    assert first.confirmed_at == NOW
    assert rig.stored().fragrance.preferences == first.preferences
    rig.clock.advance(60)
    second = rig.confirm(answers(notes=("woods",)))
    assert second.preferences.title == "Woody"
    assert second.confirmed_at > first.confirmed_at
    assert len(rig.profiles.saves) == 2


def test_invalid_confirm_keeps_old_fact_without_catalog_call():
    rig = Rig()
    first = rig.confirm(answers())
    with pytest.raises(InvalidFragranceQuiz):
        rig.confirm(
            answers(
                notes=("unknown",),
                favourites=(Favorite(provider_id="missing", label="Missing"),),
            )
        )
    assert rig.catalog.calls == 0
    assert rig.stored().fragrance.preferences == first.preferences
    assert len(rig.profiles.saves) == 1


def test_confirm_preserves_update_made_during_external_lookup_and_clear_is_idempotent():
    rig = Rig()
    gender = GenderFact(value="female", confirmed_at=NOW)

    async def update():
        profile = await rig.profiles.load(USER)
        await rig.profiles.save(USER, profile.set(gender, NOW))

    rig.catalog.on_lookup = update
    rig.confirm(answers(favourites=(Favorite(provider_id="missing", label="Missing"),)))
    assert rig.stored().gender == gender
    asyncio.run(rig.quiz.clear(USER))
    assert rig.stored().fragrance is None
    assert rig.stored().gender == gender
    saves = len(rig.profiles.saves)
    asyncio.run(rig.quiz.clear(USER))
    assert len(rig.profiles.saves) == saves


def test_failed_save_keeps_previously_confirmed_fact():
    rig = Rig()
    first = rig.confirm(answers(notes=("woods",)))

    async def broken(user_key, profile):
        raise RuntimeError("store down")

    rig.profiles.save = broken
    with pytest.raises(RuntimeError):
        rig.confirm(answers(notes=("citrus",)))
    kept = rig.stored().fragrance
    assert kept is not None
    assert kept.preferences.answers.notes == ("woods",)
    assert kept.confirmed_at == first.confirmed_at


def _scents():
    from coolhunter_api.domain.profile import ScentNote, ScentsFact

    return ScentsFact(
        liked=(ScentNote(note="rose", scent_class="floral"),), confirmed_at=NOW
    )


def test_confirm_deletes_the_stated_scents_in_the_same_write():
    rig = Rig()
    asyncio.run(rig.profiles.save(USER, rig.stored().set(_scents(), NOW)))
    rig.profiles.saves.clear()
    rig.confirm(answers())
    stored = rig.stored()
    assert stored.fragrance is not None and stored.scents is None
    assert len(rig.profiles.saves) == 1
    assert rig.profiles.saves[0][1].scents is None


def test_a_failed_confirm_write_leaves_the_scents_and_no_quiz():
    rig = Rig()
    asyncio.run(rig.profiles.save(USER, rig.stored().set(_scents(), NOW)))

    async def broken(user_key, profile):
        raise RuntimeError("store down")

    rig.profiles.save = broken
    with pytest.raises(RuntimeError):
        rig.confirm(answers())
    assert rig.stored().scents == _scents()
    assert rig.stored().fragrance is None


def test_clear_removes_the_quiz_and_the_scents_together_or_scents_alone():
    rig = Rig()
    both = rig.stored().set(_scents(), NOW)
    asyncio.run(rig.profiles.save(USER, both))
    rig.confirm(answers())
    asyncio.run(rig.profiles.save(USER, rig.stored().set(_scents(), NOW)))
    rig.profiles.saves.clear()
    asyncio.run(rig.quiz.clear(USER))
    assert rig.stored().fragrance is None and rig.stored().scents is None
    assert len(rig.profiles.saves) == 1
    asyncio.run(rig.profiles.save(USER, rig.stored().set(_scents(), NOW)))
    asyncio.run(rig.quiz.clear(USER))
    assert rig.stored().scents is None


def test_clearing_the_quiz_does_not_bring_deleted_scents_back():
    rig = Rig()
    asyncio.run(rig.profiles.save(USER, rig.stored().set(_scents(), NOW)))
    rig.confirm(answers())
    asyncio.run(rig.quiz.clear(USER))
    assert rig.stored().scents is None
