from coolhunter_api.domain.fragrance import FragranceProfile
from coolhunter_api.domain.fragrance_quiz import Favorite, FragranceAnswers
from coolhunter_api.domain.fragrance_ranking import rank_fragrances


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


def perfume(id, accords=None, **changes):
    return FragranceProfile(id=id, house="House", name=id, accords=accords, **changes)


def test_weighted_scent_overlap_and_explanation():
    ranked = rank_fragrances(
        answers(),
        (),
        (
            perfume("one", ("citrus",)),
            perfume("both", ("woody", "citrus")),
        ),
    )
    assert [(m.fragrance.id, m.score) for m in ranked] == [("both", 1), ("one", 0.5)]
    assert ranked[0].reasons == ("Your selected scents: Citrus, Woods",)


def test_favourite_similarity_dominates_mood_and_excludes_favourite():
    favourite = perfume("favorite", ("woody", "leather"))
    state = answers(
        favourites=(Favorite(provider_id="favorite", label="Favorite"),),
        notes=("unsure",),
        moods=("fresh",),
    )
    matches = rank_fragrances(
        state,
        (favourite,),
        (
            favourite,
            perfume("same", ("woody", "leather")),
            perfume("fresh", ("citrus", "green", "marine")),
        ),
    )
    assert [m.fragrance.id for m in matches] == ["same", "fresh"]
    assert matches[0].score > matches[1].score


def test_avoidance_excludes_matching_and_unknown_evidence():
    matches = rank_fragrances(
        answers(avoids=("smoke",)),
        (),
        (
            perfume("smoke", ("citrus", "leather")),
            perfume("unknown"),
            perfume("safe", ("citrus",)),
        ),
    )
    assert [m.fragrance.id for m in matches] == ["safe"]


def test_missing_projection_is_unknown_not_a_zero_score():
    matches = rank_fragrances(
        answers(notes=("citrus",), projection="close"),
        (),
        (
            perfume("unknown", ("citrus",)),
            perfume("strong", ("citrus",), projection=5),
        ),
    )
    assert matches[0].fragrance.id == "unknown"
    assert matches[0].score == 1
    assert matches[1].score < 1


def test_fragrance_free_and_no_comparable_evidence_return_no_matches():
    candidates = (perfume("a", ("mystery",)),)
    assert rank_fragrances(answers(avoids=("no-fragrance",)), (), candidates) == ()
    assert rank_fragrances(answers(), (), candidates) == ()


def test_no_preference_discovery_is_stable_and_deduplicated():
    candidates = (perfume("z"), perfume("a"), perfume("b"), perfume("a"), perfume("c"))
    matches = rank_fragrances(answers(notes=("unsure",)), (), candidates)
    assert [m.fragrance.id for m in matches] == ["a", "b", "c"]
    assert all(
        m.score == 0 and m.reasons == ("A fragrance to explore.",) for m in matches
    )


def test_occasion_and_projection_use_only_actual_evidence():
    matches = rank_fragrances(
        answers(notes=("unsure",), occasions=("work",), projection="close"),
        (),
        (
            perfume("a", occasions=("office",), projection=2),
            perfume("b", occasions=("evening",), projection=4),
        ),
    )
    assert [m.fragrance.id for m in matches] == ["a"]
    assert matches[0].reasons == (
        "Fits your occasion: Work",
        "Matches your preferred projection: Close to skin",
    )


def test_unmappable_home_occasion_neither_rewards_nor_penalises_occasion_data():
    state = answers(notes=("citrus",), occasions=("home",))
    ranked = rank_fragrances(
        state,
        (),
        (
            perfume("with-data", ("citrus",), occasions=("casual",)),
            perfume("no-data", ("citrus",)),
        ),
    )
    assert {m.score for m in ranked} == {1.0}


def test_mappable_occasion_still_counts():
    state = answers(notes=("citrus",), occasions=("everyday",))
    ranked = rank_fragrances(
        state,
        (),
        (
            perfume("fits", ("citrus",), occasions=("casual",)),
            perfume("misses", ("citrus",), occasions=("evening",)),
        ),
    )
    assert [(m.fragrance.id, m.score) for m in ranked] == [
        ("fits", 1.0),
        ("misses", 0.75),
    ]


def _ids(ranked):
    return {m.fragrance.id for m in ranked}


def test_scent_answers_filter_candidates_without_overlap_despite_other_fits():
    state = answers(notes=("woods",), occasions=("everyday",), projection="close")
    ranked = rank_fragrances(
        state,
        (),
        (
            perfume("off", ("citrus",), occasions=("casual",), projection=1),
            perfume("on", ("woody",)),
        ),
    )
    assert _ids(ranked) == {"on"}


def test_mood_only_answers_filter_no_overlap_and_keep_overlap():
    state = answers(notes=("unsure",), moods=("fresh",))
    ranked = rank_fragrances(
        state, (), (perfume("off", ("woody",)), perfume("on", ("citrus",)))
    )
    assert _ids(ranked) == {"on"}


def test_unresolved_favourite_alone_filters_nothing():
    state = answers(
        notes=("unsure",),
        favourites=(Favorite(provider_id=None, label="Unknown"),),
    )
    ranked = rank_fragrances(state, (), (perfume("a", ("woody",)),))
    assert _ids(ranked) == {"a"}


def test_occasion_or_projection_only_answers_filter_nothing():
    candidates = (
        perfume("a", ("woody",), occasions=("casual",), projection=1),
        perfume("b", ("citrus",)),
    )
    for changes in ({"occasions": ("everyday",)}, {"projection": "close"}):
        state = answers(notes=("unsure",), **changes)
        assert "a" in _ids(rank_fragrances(state, (), candidates))
        assert _ids(rank_fragrances(state, (), candidates)) <= {"a", "b"}


def test_avoided_favourite_accord_does_not_dilute_the_match():
    state = answers(
        notes=("unsure",),
        favourites=(Favorite(provider_id="favorite", label="Favorite"),),
        avoids=("citrus",),
    )
    matches = rank_fragrances(
        state,
        (perfume("favorite", ("citrus", "woody")),),
        (perfume("match", ("woody",)),),
    )
    assert matches[0].score == 1
