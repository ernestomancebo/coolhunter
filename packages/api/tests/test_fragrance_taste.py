from datetime import UTC, datetime

import pytest
from coolhunter_api.domain.fragrance import FragranceProfile, NotePyramid
from coolhunter_api.domain.fragrance_quiz import (
    Favorite,
    FragranceAnswers,
    derive_affinities,
    quiz_note_terms,
)
from coolhunter_api.domain.fragrance_taste import (
    FragranceTaste,
    carries,
    clashes,
    follow_provider,
    projection_label,
    rank_discovery,
)
from coolhunter_api.domain.profile import (
    FragranceFact,
    Profile,
    ScentNote,
    ScentsFact,
)

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def answers(**changes):
    return FragranceAnswers(
        **(
            {
                "version": 1,
                "favourites": (),
                "notes": ("citrus", "woods"),
                "moods": ("unsure",),
                "impressions": ("unsure",),
                "occasions": ("unsure",),
                "projection": "unsure",
                "avoids": (),
            }
            | changes
        )
    )


def quiz_profile(**changes):
    state = answers(**changes)
    return Profile(
        fragrance=FragranceFact(
            version=1, confirmed_at=NOW, preferences=derive_affinities(state, ())
        )
    )


def scents_profile(liked=(), avoided=()):
    return Profile(
        scents=ScentsFact(
            liked=tuple(ScentNote(note=n) for n in liked),
            avoided=tuple(ScentNote(note=n) for n in avoided),
            confirmed_at=NOW,
        )
    )


def perfume(id, accords=None, house="House", **changes):
    return FragranceProfile(id=id, house=house, name=id, accords=accords, **changes)


def taste(**changes):
    return FragranceTaste(
        **(
            {
                "liked_notes": (),
                "avoided_notes": (),
                "favourites": (),
                "moods": (),
                "occasions": (),
                "fragrance_free": False,
            }
            | changes
        )
    )


# --- quiz_note_terms -----------------------------------------------------------


def test_quiz_note_terms_interleave_the_class_terms_so_a_prefix_covers_each_class():
    terms = quiz_note_terms(answers(notes=("citrus", "woods")))
    assert terms[:2] == ("citrus", "woody")
    assert set(terms) >= {"bergamot", "lemon", "cedar", "sandalwood", "oud"}
    assert len(terms) == len(set(terms))


def test_quiz_note_terms_skip_unsure_and_read_the_avoids_when_asked():
    assert quiz_note_terms(answers(notes=("unsure",))) == ()
    avoided = quiz_note_terms(answers(avoids=("smoke",)), avoided=True)
    assert "leather" in avoided and "tobacco" in avoided
    fragrance_free = answers(notes=("unsure",), avoids=("no-fragrance",))
    assert quiz_note_terms(fragrance_free, avoided=True) == ()


# --- FragranceTaste.from_profile -----------------------------------------------


def test_taste_reads_the_quiz_when_there_is_one():
    profile = quiz_profile(
        notes=("sweet",),
        moods=("calm",),
        occasions=("evening", "home"),
        avoids=("smoke",),
    )
    built = FragranceTaste.from_profile(profile, ())
    assert "vanilla" in built.liked_notes
    assert "leather" in built.avoided_notes
    assert set(built.moods) == {"woods", "musk", "floral"}
    assert built.occasions == ("evening", "home")
    assert built.fragrance_free is False
    assert built.source == "quiz"


def test_taste_reads_the_quiz_and_never_the_stated_scents_too():
    # a profile holding both cannot be saved, but a stale read must not merge them
    profile = quiz_profile(notes=("citrus",)).model_copy(
        update={"scents": scents_profile(liked=("oud",)).scents}
    )
    built = FragranceTaste.from_profile(profile, ())
    assert "oud" not in built.liked_notes
    assert "bergamot" in built.liked_notes


def test_taste_reads_the_stated_scents_without_a_quiz():
    built = FragranceTaste.from_profile(
        scents_profile(liked=("Vanilla", "amber"), avoided=("oud",)), ()
    )
    assert built.liked_notes == ("vanilla", "amber")
    assert built.avoided_notes == ("oud",)
    assert built.favourites == ()
    assert built.source == "scents"


def test_taste_is_empty_without_quiz_or_scents():
    built = FragranceTaste.from_profile(Profile(), (perfume("fav", ("woody",)),))
    assert built == FragranceTaste.empty()
    assert built.is_empty


def test_fragrance_free_quiz_sets_the_flag():
    profile = quiz_profile(notes=("unsure",), avoids=("no-fragrance",))
    assert FragranceTaste.from_profile(profile, ()).fragrance_free is True


def test_quiz_favourites_are_the_resolved_profiles_given():
    favourite = perfume("fav", ("woody",))
    profile = quiz_profile(favourites=(Favorite(provider_id="fav", label="Fav"),))
    assert FragranceTaste.from_profile(profile, (favourite,)).favourites == (favourite,)


def test_request_notes_are_added_on_top_and_the_latest_statement_wins():
    base = FragranceTaste.from_profile(
        scents_profile(liked=("vanilla",), avoided=("oud", "rose")), ()
    )
    merged = base.with_request(
        liked_notes=("Rose",), avoided_notes=("vanilla",), occasion="evening"
    )
    assert merged.liked_notes == ("rose",)
    assert merged.avoided_notes == ("vanilla", "oud")
    assert merged.occasions == ("evening",)
    # the saved taste itself is unchanged
    assert base.liked_notes == ("vanilla",)


# --- rank_discovery ---------------------------------------------------------------


def test_note_signal_scores_the_share_of_liked_note_groups():
    ranked = rank_discovery(
        taste(liked_notes=("bergamot", "cedar")),
        (perfume("one", ("bergamot",)), perfume("both", ("cedar", "bergamot"))),
    )
    assert [(m.fragrance.id, m.score) for m in ranked] == [("both", 1), ("one", 0.5)]


def test_weights_match_the_quiz_and_normalise_without_projection():
    favourite = perfume("fav", ("leather",))
    wanted = taste(
        favourites=(favourite,),
        liked_notes=("bergamot",),
        moods=("woods",),
        occasions=("evening",),
    )
    candidate = perfume(
        "pick",
        ("bergamot",),
        occasions=("evening",),
        projection=5,
    )
    # notes 30 + occasion 10 of 40 + 30 + 15 + 10: projection is never scored
    (match,) = rank_discovery(wanted, (candidate,))
    assert match.score == pytest.approx(40 / 95)


def test_an_unknown_occasion_is_left_out_of_the_normalisation():
    ranked = rank_discovery(
        taste(liked_notes=("bergamot",), occasions=("evening",)),
        (perfume("pick", ("bergamot",)),),
    )
    assert ranked[0].score == 1


def test_a_candidate_with_an_avoided_note_is_dropped_even_when_ranked_first():
    candidates = (
        perfume(
            "first",
            ("citrus",),
            pyramid=NotePyramid(base=("Oud Wood",)),
        ),
        perfume("second", ("citrus",)),
        perfume("keyed", ("citrus",), key_notes=("oud",)),
    )
    ranked = rank_discovery(
        taste(liked_notes=("citrus",), avoided_notes=("oud",)), candidates
    )
    assert [m.fragrance.id for m in ranked] == ["second"]


def test_avoided_notes_drop_candidates_without_scent_evidence():
    ranked = rank_discovery(
        taste(avoided_notes=("oud",)),
        (perfume("bare"), perfume("known", ("citrus",))),
    )
    assert [m.fragrance.id for m in ranked] == ["known"]


def test_without_avoided_notes_a_bare_candidate_stays():
    ranked = rank_discovery(taste(), (perfume("bare"),))
    assert [m.fragrance.id for m in ranked] == ["bare"]


def test_favourites_and_repeats_are_dropped():
    favourite = perfume("fav", ("woody",))
    ranked = rank_discovery(
        taste(favourites=(favourite,)),
        (favourite, perfume("other", ("woody",)), perfume("other", ("woody",))),
    )
    assert [m.fragrance.id for m in ranked] == ["other"]


def test_fragrance_free_returns_nothing():
    assert rank_discovery(taste(fragrance_free=True), (perfume("a", ("woody",)),)) == ()


def test_stable_order_and_limit():
    candidates = tuple(
        perfume(id, ("citrus",), house=house)
        for id, house in (("b", "Beta"), ("a", "Beta"), ("c", "Alpha"))
    )
    ranked = rank_discovery(taste(liked_notes=("citrus",)), candidates, limit=2)
    assert [m.fragrance.id for m in ranked] == ["c", "a"]


def test_reasons_name_only_the_notes_the_candidate_carries():
    candidate = perfume(
        "pick",
        ("vanilla", "amber"),
        occasions=("evening",),
        character="A cosy vanilla",
    )
    (match,) = rank_discovery(
        taste(liked_notes=("vanilla", "amber", "rose"), occasions=("evening",)),
        (candidate,),
    )
    assert match.reasons == (
        "Has vanilla and amber, which you like.",
        "Suited to evening wear.",
    )


def test_favourite_reason_names_the_shared_notes_not_the_favourite():
    favourite = perfume("Secret Favourite", ("cedar", "leather"))
    (match,) = rank_discovery(
        taste(favourites=(favourite,)), (perfume("pick", ("cedar", "citrus")),)
    )
    assert match.reasons == ("Shares cedar with one of your favourites.",)


def test_mood_counts_in_the_score_but_never_in_the_reasons():
    (match,) = rank_discovery(taste(moods=("woods",)), (perfume("pick", ("cedar",)),))
    assert match.score == 1
    assert match.reasons == ()


def test_projection_label():
    assert [projection_label(v) for v in (None, 1, 2, 3, 4, 5, 9)] == [
        None,
        "Close to skin",
        "Close to skin",
        "Moderate",
        "Prominent",
        "Prominent",
        None,
    ]


def test_notes_match_as_whole_words_on_normalised_text():
    assert carries(("Oud Wood",), "oud")
    assert carries(("Turkish Rosé",), "rose")
    assert not carries(("ambergris",), "amber")
    assert not carries(("citrus",), "")


def test_follow_provider_keeps_the_order_and_names_notes_shared_with_the_seed():
    seed = perfume("seed", ("cedar", "vetiver"))
    kept = follow_provider(
        taste(avoided_notes=("oud",)),
        (
            perfume("z", ("cedar",)),
            seed,
            perfume("oudy", ("oud",)),
            perfume("a", ("citrus",)),
        ),
        seed=seed,
    )
    assert [m.fragrance.id for m in kept] == ["z", "a"]
    assert kept[0].reasons == ("Shares cedar with seed.",)
    assert follow_provider(taste(fragrance_free=True), (perfume("z"),)) == ()


@pytest.mark.parametrize(
    ("term", "note"),
    [
        ("Tonka", "tonka bean"),
        ("Roses", "rose"),
        ("Oud Wood", "oud"),
        ("rose", "roses"),
        ("Berries", "berry"),
        ("White Musk", "musk"),
    ],
)
def test_an_avoided_note_clashes_both_ways_on_whole_words(term, note):
    assert clashes((term,), note)


@pytest.mark.parametrize(
    ("term", "note"),
    [("Primrose", "rose"), ("Season", "sea"), ("ambergris", "amber"), ("x", "")],
)
def test_an_avoided_note_never_clashes_inside_another_word(term, note):
    assert not clashes((term,), note)


def test_a_short_provider_term_carrying_an_avoided_phrase_is_dropped():
    ranked = rank_discovery(
        taste(avoided_notes=("tonka bean",)),
        (perfume("tonka", ("Tonka",)), perfume("roses", ("Roses",))),
    )
    assert [m.fragrance.id for m in ranked] == ["roses"]
    ranked = rank_discovery(
        taste(avoided_notes=("rose",)),
        (perfume("roses", ("Roses",)), perfume("prim", ("Primrose",))),
    )
    assert [m.fragrance.id for m in ranked] == ["prim"]


def test_a_stated_avoid_drops_a_shorter_provider_term_that_begins_it():
    stated = FragranceTaste.from_profile(scents_profile(avoided=("tonka bean",)), ())
    assert stated.expanded_avoids == ()
    ranked = rank_discovery(
        stated, (perfume("tonka", ("Tonka",)), perfume("ok", ("citrus",)))
    )
    assert [m.fragrance.id for m in ranked] == ["ok"]


def test_a_quiz_avoid_class_never_drops_by_a_shorter_term():
    quiz = FragranceTaste.from_profile(quiz_profile(avoids=("spice",)), ())
    assert "fresh spicy" in quiz.expanded_avoids
    ranked = rank_discovery(
        quiz,
        (
            perfume("fresh", ("fresh",)),
            perfume("peppery", ("Pink Pepper",)),
            perfume("spicy", ("Fresh Spicy",)),
        ),
    )
    assert [m.fragrance.id for m in ranked] == ["fresh"]


def test_a_request_avoid_is_person_stated_even_when_the_quiz_expands_it():
    quiz = FragranceTaste.from_profile(quiz_profile(avoids=("sweet",)), ())
    merged = quiz.with_request(avoided_notes=("Tonka Bean",))
    assert "tonka bean" not in merged.expanded_avoids
    ranked = rank_discovery(
        merged, (perfume("tonka", ("Tonka",)), perfume("ok", ("citrus",)))
    )
    assert [m.fragrance.id for m in ranked] == ["ok"]


def test_whole_words_still_hold_for_stated_and_quiz_avoids():
    for built in (
        taste(avoided_notes=("rose", "sea")),
        taste(avoided_notes=("rose", "sea"), expanded_avoids=("rose", "sea")),
    ):
        ranked = rank_discovery(
            built, (perfume("prim", ("Primrose",)), perfume("sn", ("Season",)))
        )
        assert [m.fragrance.id for m in ranked] == ["prim", "sn"]
