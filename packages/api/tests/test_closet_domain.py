"""The garment record: wear facts, colour names, readings and the person's corrections."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import pytest
from coolhunter_api.domain.closet import (
    COLOURS,
    NEUTRAL_NAMES,
    TYPES,
    Answer,
    Garment,
    GarmentColour,
    Kind,
    Look,
    Owner,
    apply_reading,
    correct,
    lab_of,
    main_colour,
    nearest_colour_name,
)
from coolhunter_api.platform.errors import InvalidGarmentChange


def garment(**changes: Any) -> Garment:
    stored = {"id": "g1", "created_at": datetime(2026, 12, 25, 18, tzinfo=UTC)}
    return Garment.model_validate(stored | changes)


def colour(name: str, share: float) -> GarmentColour:
    return GarmentColour(name=name, lab=lab_of(COLOURS[name]), share=share)


def test_every_type_has_facts() -> None:
    assert len(TYPES) == 53
    assert TYPES["dress"].covers == {"torso", "legs"}


def test_wear_facts_follow_the_table() -> None:
    assert TYPES["overshirt"] == ("shirt", {"torso"}, {"mid", "outer"}, (2, 3), 2)
    assert TYPES["cardigan"].layers == {"mid"}
    assert TYPES["cap"] == ("accessory", {"head"}, frozenset(), (1, 2), 1)
    assert TYPES["tie"] == ("accessory", {"accessory"}, frozenset(), (3, 5), 1)
    assert TYPES["boots"] == ("shoes", {"feet"}, frozenset(), (2, 4), 2)


def test_the_first_eight_colours_are_neutral() -> None:
    assert len(COLOURS) == 20
    assert NEUTRAL_NAMES == {
        "black", "white", "ivory", "grey", "navy", "denim", "beige", "brown"
    }  # fmt: skip


def test_nearest_names() -> None:
    assert nearest_colour_name(lab_of("#fffdf5")) in {"white", "ivory"}
    assert nearest_colour_name(lab_of("#101418")) == "black"


def test_reading_keeps_answers() -> None:
    owner = Owner(fit=Answer(value="poor", asked_on=date(2026, 12, 25)))
    before = garment(owner=owner, reading="needs_retake", retake_reason="too_alike")

    after = apply_reading(
        before,
        Kind(family="shirt", type="shirt"),
        Look(pattern="plain"),
        "closet/g1.png",
    )

    assert after.owner == before.owner
    assert after.reading == "ready"
    assert after.retake_reason is None
    assert after.kind == Kind(family="shirt", type="shirt")
    assert after.look == Look(pattern="plain")
    assert after.cutout == "closet/g1.png"


def test_reading_never_overwrites_a_correction() -> None:
    before = correct(garment(), type="overshirt")

    after = apply_reading(before, Kind(family="shirt", type="shirt"), Look(), None)

    assert after.kind == Kind(family="shirt", type="overshirt")


def test_reading_keeps_corrected_colour_and_pattern() -> None:
    before = correct(garment(), color="olive", pattern="striped")
    reading = Look(
        colors=(colour("red", 1.0),),
        pattern="plain",
        details=("zip",),
        material="cotton",
    )

    after = apply_reading(before, Kind(), reading, None)

    assert after.look == Look(
        colors=(colour("olive", 1.0),),
        pattern="striped",
        details=("zip",),
        material="cotton",
    )


def test_correct_sets_family_and_marks_it() -> None:
    fixed = correct(garment(), type="jeans")

    assert fixed.kind == Kind(family="bottoms", type="jeans")
    assert "kind.type" in fixed.corrected


def test_correcting_twice_marks_each_field_once() -> None:
    fixed = correct(correct(garment(), type="jeans"), type="chinos", color="navy")

    assert fixed.corrected == ("kind.type", "look.colors")


def test_correct_refuses_unknown_type() -> None:
    with pytest.raises(InvalidGarmentChange) as error:
        correct(garment(), type="cape")

    assert "cape" not in str(error.value)


def test_correct_refuses_unknown_colour() -> None:
    with pytest.raises(InvalidGarmentChange) as error:
        correct(garment(), color="mauve")

    assert "mauve" not in str(error.value)


def test_unknown_stored_key_is_ignored() -> None:
    loaded = garment(future=1, look={"pattern": "plain", "future": 1})

    assert loaded == garment(look={"pattern": "plain"})


def test_equal_shares_pick_a_stable_main_colour() -> None:
    navy, white = colour("navy", 0.5), colour("white", 0.5)

    first = main_colour(garment(look=Look(colors=(navy, white))))
    second = main_colour(garment(look=Look(colors=(white, navy))))

    assert first == second == white


def test_main_colour_has_the_largest_share() -> None:
    colors = (colour("black", 0.3), colour("red", 0.7))

    assert main_colour(garment(look=Look(colors=colors))) == colour("red", 0.7)
    assert main_colour(garment()) is None


def test_an_unlisted_stored_colour_ranks_last() -> None:
    unlisted = GarmentColour(name="mauve", lab=(50.0, 20.0, 0.0), share=0.5)
    purple = colour("purple", 0.5)

    for colors in ((unlisted, purple), (purple, unlisted)):
        assert main_colour(garment(look=Look(colors=colors))) == purple
    assert main_colour(garment(look=Look(colors=(unlisted,)))) == unlisted
