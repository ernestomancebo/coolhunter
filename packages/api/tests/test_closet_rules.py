from datetime import UTC, date, datetime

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
    lab_of,
)
from coolhunter_api.domain.closet_rules import (
    ROLES,
    Taste,
    Tip,
    find_gaps,
    is_ideal,
    is_off,
    judge,
    pairs,
    roles_filled_by,
    shown_roles,
    taste_of,
)
from coolhunter_api.domain.profile import PersonalStyleFact, Profile, Season
from coolhunter_api.domain.style_quiz import Affinity, StyleResult

_DAY = date(2026, 12, 25)
_NOW = datetime(2026, 12, 25, tzinfo=UTC)

WARM = Taste(season=Season.WARM_AUTUMN, avoided=frozenset({"colours.vibrant"}))


def garment(
    type, color, *, worn=True, fit="good", pattern="plain", material=None, **kw
) -> Garment:
    kw.setdefault("id", f"{type}-{color}-{pattern}")
    kw.setdefault("reading", "ready")
    return Garment(
        kind=Kind(family=TYPES[type].family, type=type),
        look=Look(
            colors=(GarmentColour(name=color, lab=lab_of(COLOURS[color]), share=1.0),),
            pattern=pattern,
            material=material,
        ),
        owner=Owner(
            still_wears=None if worn is None else Answer(value=worn, asked_on=_DAY),
            fit=None if fit is None else Answer(value=fit, asked_on=_DAY),
            keep_anyway=kw.pop("keep_anyway", False),
        ),
        created_at=_NOW,
        **kw,
    )


@pytest.mark.parametrize(
    ("g", "verdict", "reason"),
    [
        (
            garment("blazer", "grey", keep_anyway=True, fit="poor"),
            "stay",
            "You chose to keep it.",
        ),
        (garment("blazer", "grey", fit="poor"), "go", "It doesn't fit well."),
        (garment("shirt", "white"), "stay", "A basic you still wear."),
        (
            garment("shirt", "white", worn=False),
            "upgrade",
            (
                "A useful basic, but not your best shade or style. "
                "Keep it until you find a better one."
            ),
        ),
        (garment("hoodie", "brown"), "stay", "You still wear it."),
        (
            garment("hoodie", "pink"),
            "combine",
            "You wear it, though it isn't your best colour.",
        ),
        (
            garment("hoodie", "brown", worn=False),
            "combine",
            "It suits you, but you don't wear it.",
        ),
        (
            garment("hoodie", "pink", worn=False),
            "go",
            "You don't wear it, and it isn't your colour.",
        ),
    ],
)
def test_each_row_of_the_table(g, verdict, reason):
    judgement = judge(g, [g], WARM)
    assert (judgement.verdict, judgement.reason) == (verdict, reason)


@pytest.mark.parametrize(
    ("g", "avoided", "reason"),
    [
        (
            garment("hoodie", "red"),
            "colours.vibrant",
            "You wear it, though you'd rather avoid vibrant colours.",
        ),
        (
            garment("hoodie", "brown", worn=False, material="leather"),
            "materials.leather",
            "You don't wear it, and you'd rather avoid leather.",
        ),
    ],
)
def test_an_avoided_thing_is_named(g, avoided, reason):
    taste = Taste(avoided=frozenset({avoided}))
    assert judge(g, [g], taste).reason == reason


@pytest.mark.parametrize(
    ("option", "color"),
    [
        ("colours.black-and-dark", "black"),
        ("colours.neutral", "grey"),
        ("colours.earthy", "brown"),
        ("colours.pastel", "light blue"),
        ("colours.vibrant", "red"),
        ("colours.jewel", "purple"),
    ],
)
def test_each_avoided_colour_group(option, color):
    g = garment("sneakers", color)
    assert is_off(g, Taste(avoided=frozenset({option})))
    assert not is_off(g, Taste())


def test_first_matching_row_wins():
    g = garment("shirt", "white", fit="poor", keep_anyway=True)
    assert judge(g, [g], WARM).verdict == "stay"


@pytest.mark.parametrize(
    "g",
    [
        garment("shirt", "white", fit=None),
        garment("shirt", "white", worn=None),
        garment("shirt", "white", reading="queued"),
        garment("shirt", "white", fit=None, keep_anyway=True),
    ],
)
def test_no_verdict_until_both_answers(g):
    assert judge(g, [g], WARM) is None


def test_no_profile_only_poor_fit_goes():
    for type in TYPES:
        for color in COLOURS:
            for worn in (True, False):
                for fit in ("good", "poor"):
                    g = garment(type, color, worn=worn, fit=fit)
                    assert (judge(g, [g], Taste()).verdict == "go") == (fit == "poor")


def test_worn_basic_always_stays():
    g = garment("shirt", "white")
    judgement = judge(g, [g], WARM)
    assert judgement.verdict == "stay"
    assert judgement.tip == Tip(text="Next time, try cream.")


def test_no_colour_tip_when_the_colour_is_not_the_problem():
    g = garment("shirt", "ivory", material="linen")
    taste = Taste(avoided=frozenset({"materials.linen"}))
    judgement = judge(g, [g], taste)
    assert (judgement.verdict, judgement.tip) == ("stay", None)


def test_the_suggested_shade_is_never_an_avoided_one():
    g = garment("jeans", "black")
    taste = Taste(
        season=Season.COOL_WINTER, avoided=frozenset({"colours.black-and-dark"})
    )
    tip = judge(g, [g], taste).tip
    assert tip is not None
    assert tip.text not in ("Next time, try black.", "Next time, try charcoal.")


def test_unworn_white_shirt_upgrades_in_warm_autumn_and_combines_in_cool_winter():
    g = garment("shirt", "white", worn=False)
    assert judge(g, [g], WARM).verdict == "upgrade"
    assert judge(g, [g], Taste(season=Season.COOL_WINTER)).verdict == "combine"


@pytest.mark.parametrize("season", Season)
@pytest.mark.parametrize("color", sorted(NEUTRAL_NAMES))
def test_neutrals_never_clash(color, season):
    assert not is_off(garment("shirt", color), Taste(season=season))


def test_off_colour_on_trousers_is_not_off():
    assert is_off(garment("sweater", "pink"), WARM)
    assert not is_off(garment("trousers", "pink"), WARM)
    assert is_ideal(garment("trousers", "pink"), WARM)


def test_silhouettes_and_aesthetics_are_ignored():
    taste = Taste(
        avoided=frozenset({"silhouette.classic", "aesthetics.minimalist"}),
    )
    g = garment("blazer", "black")
    assert not is_off(g, taste)
    assert is_ideal(g, taste)


def test_taste_of_reads_the_profile():
    assert taste_of(Profile()) == Taste()
    result = StyleResult(
        affinities=(Affinity(archetype="classic", percent=100.0),),
        primary=("classic",),
        secondary=(),
        liked=(),
        avoided=("colours.pastel", "materials.lace"),
    )
    profile = Profile(
        colour={"season": Season.SOFT_SUMMER, "confirmed_at": _NOW},
        gender={"value": "female", "confirmed_at": _NOW},
        personal_style=PersonalStyleFact(
            version=1, answers=(), result=result, confirmed_at=_NOW
        ),
    )
    assert taste_of(profile) == Taste(
        season=Season.SOFT_SUMMER,
        avoided=frozenset({"colours.pastel", "materials.lace"}),
        gender="female",
    )


_FILLS = {
    "white_shirt": ("blouse", "ivory"),
    "neutral_tee": ("long_sleeve_tee", "navy"),
    "plain_knit": ("cardigan", "green"),
    "dark_jeans": ("jeans", "navy"),
    "neutral_trousers": ("chinos", "beige"),
    "blazer": ("suit_jacket", "green"),
    "coat": ("parka", "green"),
    "clean_sneakers": ("sneakers", "white"),
    "smart_shoes": ("loafers", "brown"),
    "dress_or_skirt": ("skirt", "red"),
}
_EVERY_ROLE = {role.id: True for role in ROLES}


def _missing(closet, taste=None, choices=_EVERY_ROLE):
    gaps = find_gaps(closet, taste or Taste(), choices)
    return {gap.role: gap.text for gap in gaps}


@pytest.mark.parametrize("role", ROLES, ids=lambda role: role.id)
def test_each_role_filled_and_missing(role):
    type, color = _FILLS[role.id]
    g = garment(type, color)
    assert roles_filled_by(g) == (role.id,)
    assert roles_filled_by(garment(type, color, pattern="striped")) == ()
    assert role.id not in _missing([g])
    gap = _missing([])[role.id]
    if role.id == "white_shirt":
        assert gap == "You have no plain white shirt."
    else:
        assert gap == f"You have no {role.label.lower()}."


@pytest.mark.parametrize(
    "g",
    [
        garment("shirt", "blue"),
        garment("t_shirt", "red"),
        garment("jeans", "light blue"),
        garment("trousers", "green"),
    ],
)
def test_a_wrong_colour_fills_no_role(g):
    assert roles_filled_by(g) == ()


def test_gaps_come_in_table_order_and_suggest_a_near_white():
    gaps = find_gaps([], Taste(season=Season.COOL_WINTER), _EVERY_ROLE)
    assert [gap.role for gap in gaps] == [role.id for role in ROLES]
    assert gaps[0].label == "White shirt"
    assert gaps[0].text == "You have no plain white shirt. Look for pure white."


def test_kept_but_poor_fit_leaves_a_gap():
    for keep in (True, False):
        g = garment("shirt", "white", fit="poor", keep_anyway=keep)
        assert _missing([g])["white_shirt"] == "Yours doesn't fit any more."


def test_upgrade_fills_its_role():
    g = garment("shirt", "white", worn=False)
    assert judge(g, [g], WARM).verdict == "upgrade"
    assert "white_shirt" not in _missing([g], WARM)


def test_unanswered_garment_fills_nothing():
    assert "white_shirt" in _missing([garment("shirt", "white", worn=None)])


def test_a_candidate_fills_nothing_and_is_never_a_partner():
    candidate = garment("shirt", "white", status="candidate")
    assert "white_shirt" in _missing([candidate])
    jeans = garment("jeans", "navy", worn=False)
    assert judge(jeans, [jeans, candidate], Taste()).tip == Tip(
        text="Nothing in your closet goes with it yet."
    )


@pytest.mark.parametrize(
    ("gender", "shown"),
    [("female", True), ("non-binary", True), ("male", False), (None, False)],
)
def test_dress_role_by_gender_and_by_choice(gender, shown):
    taste = Taste(gender=gender)
    assert ("dress_or_skirt" in shown_roles(taste, {})) == shown
    assert "dress_or_skirt" in shown_roles(taste, {"dress_or_skirt": True})
    assert "dress_or_skirt" not in shown_roles(taste, {"dress_or_skirt": False})


def test_hidden_role_stays_hidden():
    assert "coat" not in shown_roles(Taste(), {"coat": False})
    assert "coat" not in _missing([], choices={"coat": False})


def test_single_garment_closet_has_an_honest_tip():
    g = garment("hoodie", "brown", worn=False)
    assert judge(g, [g], WARM).tip == Tip(
        text="Nothing in your closet goes with it yet."
    )


def test_a_tip_names_the_partner():
    tee = garment("t_shirt", "ivory", worn=False)
    jeans = garment("jeans", "light blue")
    assert judge(tee, [tee, jeans], Taste()).tip == Tip(
        text="Wear it with your light blue jeans.", garment_id=jeans.id
    )


def test_off_palette_near_the_face_is_layered_under_something():
    tee = garment("t_shirt", "pink")
    jeans = garment("jeans", "navy")
    blazer = garment("blazer", "brown")
    assert judge(tee, [tee, jeans, blazer], WARM).tip == Tip(
        text="Keep it away from your face: layer it under your brown blazer.",
        garment_id=blazer.id,
    )
    # nothing goes over it: trousers cannot, so the plain tip is used
    assert judge(tee, [tee, jeans], WARM).tip == Tip(
        text="Wear it with your navy jeans.", garment_id=jeans.id
    )


@pytest.mark.parametrize(
    "partner",
    [
        garment("jeans", "navy", fit="poor"),
        garment("jeans", "navy", fit=None),
        garment("jeans", "navy", reading="queued"),
        garment("jeans", "red", worn=False, material="denim"),
        garment("trousers", "navy", pattern="striped"),
    ],
)
def test_who_cannot_be_a_partner(partner):
    top = garment("t_shirt", "ivory", worn=False, pattern="graphic")
    taste = Taste(avoided=frozenset({"materials.denim"}))
    tip = judge(top, [top, partner], taste).tip
    assert tip == Tip(text="Nothing in your closet goes with it yet.")


def test_pairs():
    assert pairs(garment("t_shirt", "white"), garment("jeans", "navy"))
    assert pairs(garment("t_shirt", "white"), garment("cardigan", "navy"))
    assert not pairs(garment("shirt", "white"), garment("sweater", "navy"))
    assert not pairs(garment("jeans", "navy"), garment("chinos", "beige"))
    # formality 1-2 against 3-5
    assert not pairs(garment("tank_top", "white"), garment("trousers", "navy"))


def test_two_patterned_pieces_do_not_pair():
    a = garment("t_shirt", "white", pattern="striped")
    assert not pairs(a, garment("jeans", "navy", pattern="checked"))
    assert pairs(a, garment("jeans", "navy"))


def test_same_input_same_output():
    top = garment("t_shirt", "ivory", worn=False)
    closet = [top, garment("jeans", "navy"), garment("chinos", "beige")]
    assert judge(top, closet, WARM) == judge(top, closet[::-1], WARM)
    assert find_gaps(closet, WARM, {}) == find_gaps(closet[::-1], WARM, {})


@pytest.mark.parametrize("one_piece", ["dress", "jumpsuit"])
@pytest.mark.parametrize(
    "other", ["jeans", "skirt", "t_shirt", "blouse", "dress", "jumpsuit"]
)
def test_a_one_piece_needs_the_other_to_add_a_layer(one_piece, other):
    a, b = garment(one_piece, "navy"), garment(other, "black", id="other")
    assert not pairs(a, b)
    assert not pairs(b, a)


@pytest.mark.parametrize("other", ["cardigan", "blazer", "coat"])
def test_a_one_piece_pairs_with_a_layer_over_it(other):
    a, b = garment("dress", "navy"), garment(other, "black")
    assert pairs(a, b)
    assert pairs(b, a)


@pytest.mark.parametrize(
    ("partner", "verdict"),
    [
        (garment("sweater", "pink", worn=False), "upgrade"),
        (garment("hoodie", "pink", worn=False, keep_anyway=True), "stay"),
    ],
)
def test_an_unworn_off_piece_that_is_not_going_is_a_partner(partner, verdict):
    jeans = garment("jeans", "navy", worn=False)
    assert judge(partner, [partner, jeans], WARM).verdict == verdict
    assert judge(jeans, [jeans, partner], WARM).tip.garment_id == partner.id


def test_a_kept_piece_that_does_not_fit_is_still_no_partner():
    hoodie = garment("hoodie", "pink", worn=False, fit="poor", keep_anyway=True)
    jeans = garment("jeans", "navy", worn=False)
    assert judge(jeans, [jeans, hoodie], WARM).tip.garment_id is None


@pytest.mark.parametrize("type", ["denim_jacket", "denim_shirt"])
def test_a_tip_does_not_say_the_colour_twice(type):
    tee = garment("t_shirt", "ivory", worn=False)
    partner = garment(type, "denim")
    name = type.replace("_", " ")
    assert judge(tee, [tee, partner], Taste()).tip.text == f"Wear it with your {name}."


def _of(*families):
    return {name for name, facts in TYPES.items() if facts.family in families}


_ITEMS = _of("shoes", "accessory")
_ON_LEGS = _of("bottoms", "one_piece")

# the spec's pairing table, row by row
_TABLE = [
    (("loafers", "derby_shoes", "boots", "ankle_boots", "heels", "flats"), _ON_LEGS),
    (("sneakers", "sandals"), _ON_LEGS - {"trousers"}),
    (
        ("belt",),
        {
            "jeans",
            "trousers",
            "chinos",
            "cargo_trousers",
            "shorts",
            "skirt",
            "dress",
            "jumpsuit",
        },
    ),
    (("tie",), {"shirt", "denim_shirt"}),
    (("scarf", "gloves", "hat"), _of("coat", "jacket") - {"waistcoat"}),
    (("cap",), _of("top", "knit", "jacket", "coat")),
    (("bag",), set(TYPES) - _ITEMS),
]


def _ranges_overlap(a, b):
    (low, high), (other_low, other_high) = TYPES[a].formality, TYPES[b].formality
    return low <= other_high and other_low <= high


def test_the_pairing_table_has_a_row_for_every_shoe_and_accessory():
    assert sorted(item for items, _ in _TABLE for item in items) == sorted(_ITEMS)


@pytest.mark.parametrize(
    ("item", "goes_with"),
    [(item, goes_with) for items, goes_with in _TABLE for item in items],
)
def test_each_row_of_the_pairing_table(item, goes_with):
    a = garment(item, "black")
    expected = {type for type in goes_with if _ranges_overlap(item, type)}
    assert expected
    for type in set(TYPES) - _ITEMS:
        b = garment(type, "navy")
        assert pairs(a, b) == (type in expected), type
        assert pairs(b, a) == (type in expected), type


def test_shoes_and_accessories_never_pair_with_each_other():
    for first in _ITEMS:
        for second in _ITEMS:
            assert not pairs(garment(first, "black"), garment(second, "navy"))


def test_a_shoe_or_accessory_still_needs_overlap_and_at_most_one_pattern():
    # formality 1-2 against 3-5
    assert not pairs(garment("cap", "black"), garment("coat", "navy"))
    belt = garment("belt", "brown", pattern="striped")
    assert not pairs(belt, garment("jeans", "navy", pattern="checked"))
    assert pairs(belt, garment("jeans", "navy"))


def test_an_optional_tie_goes_with_a_denim_shirt():
    assert pairs(garment("tie", "navy"), garment("denim_shirt", "denim"))


def test_a_tip_names_clothing_then_shoes_then_accessories():
    skirt = garment("skirt", "navy", worn=False)
    tee = garment("t_shirt", "ivory")
    loafers = garment("loafers", "brown")
    belt = garment("belt", "brown")

    def named(*partners):
        return judge(skirt, [skirt, *partners], Taste()).tip.garment_id

    assert named(belt, loafers, tee) == tee.id
    assert named(belt, loafers) == loafers.id
    assert named(belt) == belt.id


def test_clothing_comes_before_a_better_coloured_shoe():
    skirt = garment("skirt", "navy", worn=False)
    tee = garment("t_shirt", "pink")
    loafers = garment("loafers", "brown")
    assert judge(skirt, [skirt, loafers, tee], WARM).tip.garment_id == tee.id


@pytest.mark.parametrize("type", ["loafers", "belt"])
def test_a_shoe_or_accessory_gets_a_tip_naming_clothing(type):
    item = garment(type, "brown", worn=False)
    jeans = garment("jeans", "navy")
    assert judge(item, [item, jeans], Taste()).tip == Tip(
        text="Wear it with your navy jeans.", garment_id=jeans.id
    )
