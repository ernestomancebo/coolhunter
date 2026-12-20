import asyncio

import pytest
from coolhunter_api.application.profile_settings import (
    ProfileChange,
    ProfileSettings,
    SizePatch,
    missing_items,
    needs_onboarding,
)
from coolhunter_api.domain.profile import (
    ColourFact,
    CountryFact,
    GenderFact,
    Profile,
    Season,
    SizeFact,
)
from coolhunter_api.platform.errors import InvalidProfileChange
from coolhunter_api.testing import NOW, USER, FakeClock, InMemoryProfileStore


class Rig:
    def __init__(self, profile=None):
        self.profiles = InMemoryProfileStore()
        self.clock = FakeClock(NOW)
        if profile is not None:
            asyncio.run(self.profiles.save(USER, profile))
            self.profiles.saves.clear()
        self.settings = ProfileSettings(self.profiles, self.clock)

    def view(self):
        return asyncio.run(self.settings.view(USER))

    def change(self, change):
        return asyncio.run(self.settings.change(USER, change))


def test_view_of_an_unknown_user_needs_onboarding():
    view = Rig().view()
    assert view.onboarding.needed is True
    assert view.onboarding.signal is False
    assert view.onboarding.onboarded is None
    assert view.sizes == ()
    assert view.colour is None


def test_the_first_view_records_joined_at_and_a_second_does_not_change_it():
    rig = Rig()
    first = rig.view()
    assert first.joined_at == NOW
    assert len(rig.profiles.saves) == 1
    rig.clock.advance(3600)
    second = rig.view()
    assert second.joined_at == NOW
    assert len(rig.profiles.saves) == 1


def test_a_returning_user_with_facts_does_not_need_onboarding_and_gets_no_signal():
    profile = Profile(gender=GenderFact(value="female", confirmed_at=NOW))
    view = Rig(profile).view()
    assert view.onboarding.needed is False
    assert view.onboarding.signal is False
    assert view.onboarding.onboarded is None


def test_a_user_who_skipped_does_not_need_onboarding_even_with_an_empty_profile():
    rig = Rig()
    view = rig.change(ProfileChange(onboarded="skipped"))
    assert view.onboarding.needed is False
    assert view.onboarding.onboarded.outcome == "skipped"
    assert view.onboarding.signal is True
    assert view.onboarding.incomplete == ("gender", "sizes", "colour", "shopping")


def test_skipping_and_completing_record_the_outcome_with_the_time():
    skipped = Rig().change(ProfileChange(onboarded="skipped"))
    assert skipped.onboarding.onboarded.outcome == "skipped"
    assert skipped.onboarding.onboarded.at == NOW
    completed = Rig().change(ProfileChange(onboarded="completed"))
    assert completed.onboarding.onboarded.outcome == "completed"
    assert completed.onboarding.onboarded.at == NOW


def test_a_second_onboarded_write_does_not_overwrite_the_first():
    rig = Rig()
    rig.change(ProfileChange(onboarded="skipped"))
    rig.clock.advance(60)
    view = rig.change(ProfileChange(onboarded="completed"))
    assert view.onboarding.onboarded.outcome == "skipped"
    assert view.onboarding.onboarded.at == NOW


def test_an_onboarded_user_missing_colour_and_country_gets_the_signal():
    profile = Profile(
        gender=GenderFact(value="male", confirmed_at=NOW),
        sizes=(
            SizeFact(
                garment_class="top", value="M", notation="letter", confirmed_at=NOW
            ),
        ),
    )
    rig = Rig(profile)
    view = rig.change(ProfileChange(onboarded="completed"))
    assert view.onboarding.signal is True
    assert view.onboarding.incomplete == ("colour", "shopping")


def test_the_signal_goes_when_the_facts_are_filled():
    rig = Rig()
    rig.change(ProfileChange(onboarded="skipped"))
    view = rig.change(
        ProfileChange(
            gender="female",
            sizes=(SizePatch(garment_class="top", notation="letter", value="S"),),
            country="FR",
        )
    )
    assert view.onboarding.incomplete == ("colour",)
    profile = asyncio.run(rig.profiles.load(USER)).model_copy(
        update={"colour": ColourFact(season=Season.SOFT_AUTUMN, confirmed_at=NOW)}
    )
    asyncio.run(rig.profiles.save(USER, profile))
    view = rig.view()
    assert view.onboarding.incomplete == ()
    assert view.onboarding.signal is False


def test_change_sets_gender_sizes_country_and_currency():
    view = Rig().change(
        ProfileChange(
            gender="non-binary",
            sizes=(SizePatch(garment_class="top", notation="letter", value=" M "),),
            country="de",
            currency="eur",
        )
    )
    assert view.gender == "non-binary"
    assert [(s.garment_class, s.notation, s.value) for s in view.sizes] == [
        ("top", "letter", "M")
    ]
    assert view.country == "DE"
    assert view.currency == "EUR"


def test_change_clears_every_notation_of_a_class():
    profile = Profile(
        sizes=(
            SizeFact(
                garment_class="top", value="M", notation="letter", confirmed_at=NOW
            ),
            SizeFact(
                garment_class="top", value="40", notation="number", confirmed_at=NOW
            ),
            SizeFact(
                garment_class="pants", value="32", notation="number", confirmed_at=NOW
            ),
        )
    )
    view = Rig(profile).change(ProfileChange(clear_sizes=("top",)))
    assert [s.garment_class for s in view.sizes] == ["pants"]


@pytest.mark.parametrize(
    "change",
    [
        {"country": "France"},
        {"country": "1"},
        {"currency": "euro"},
        {"currency": "E"},
        {"sizes": (SizePatch(garment_class="top", notation="letter", value="  "),)},
        {"sizes": (SizePatch(garment_class="top", notation="letter", value="M" * 41),)},
        {"sizes": (SizePatch(garment_class="cape", notation="letter", value="M"),)},
    ],
)
def test_a_bad_country_or_currency_is_refused(change):
    rig = Rig()
    with pytest.raises(InvalidProfileChange) as refused:
        rig.change(ProfileChange(**change))
    assert refused.value.status == 422
    assert rig.profiles.saves == []


def test_view_lists_neutrals_with_the_season():
    profile = Profile(
        colour=ColourFact(season=Season.DEEP_WINTER, confirmed_at=NOW),
        country=CountryFact(code="US", confirmed_at=NOW),
    )
    view = Rig(profile).view()
    assert view.colour.season == Season.DEEP_WINTER
    assert "black cherry" in view.colour.palette
    assert "black" in view.colour.neutrals
    assert set(view.colour.palette).isdisjoint(view.colour.neutrals)


def test_helpers_read_the_profile():
    assert needs_onboarding(Profile()) is True
    assert missing_items(Profile()) == ("gender", "sizes", "colour", "shopping")


def test_the_profile_view_carries_personal_style_or_none():
    from coolhunter_api.domain.profile import PersonalStyleFact
    from coolhunter_api.domain.style_quiz import Answer, score_answers

    assert Rig().view().personal_style is None
    answers = tuple(
        Answer(question_id=q, option_ids=(f"{q}.creative",))
        for q in ("appearance", "outfit", "silhouette", "details")
    )
    result = score_answers(answers)
    fact = PersonalStyleFact(
        version=1, answers=answers, result=result, confirmed_at=NOW
    )
    view = Rig(Profile(personal_style=fact)).view().personal_style
    assert view is not None
    assert view.version == 1
    assert view.confirmed_at == NOW
    assert view.affinities == result.affinities
    assert view.primary == ("creative",)
    assert view.secondary == result.secondary
    assert view.liked == result.liked
    assert view.avoided == result.avoided
