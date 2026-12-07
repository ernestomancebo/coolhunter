import asyncio
import math

from coolhunter_api.domain.listing import Listing
from coolhunter_api.infrastructure.refiner import NumpyRefiner


def listing(position: int) -> Listing:
    return Listing(
        title=f"t{position}",
        price=None,
        currency=None,
        merchant=None,
        thumbnail_url="https://images.example.com/a.png",
        link=f"https://shop.example.com/{position}",
        position=position,
    )


def rank(crop, candidates, top_n=10):
    return asyncio.run(NumpyRefiner().rank(crop, candidates, top_n))


def test_best_candidate_ranks_first():
    far, near = listing(0), listing(1)
    matches = rank(
        {"a": (1.0, 0.0)}, [(far, {"a": (0.0, 1.0)}), (near, {"a": (1.0, 0.0)})]
    )
    assert [m.listing for m in matches] == [near, far]
    assert [m.rank for m in matches] == [1, 2]
    assert matches[0].score == 1 / 61


def test_rrf_fuses_two_embedders():
    x, y, z = listing(0), listing(1), listing(2)
    crop = {"a": (1.0, 0.0), "b": (1.0, 0.0)}
    candidates = [
        (x, {"a": (1.0, 0.0), "b": (0.0, 1.0)}),  # a: 1, b: 3
        (y, {"a": (0.6, 0.8), "b": (0.8, 0.6)}),  # a: 2, b: 2
        (z, {"a": (0.0, 1.0), "b": (1.0, 0.0)}),  # a: 3, b: 1
    ]
    matches = rank(crop, candidates)
    # x and z tie (1/61 + 1/63); y is 2/62, lower; tie broken by position.
    assert [m.listing for m in matches] == [x, z, y]
    assert abs(matches[0].score - (1 / 61 + 1 / 63)) < 1e-12
    assert abs(matches[2].score - 2 / 62) < 1e-12


def test_top_n_limits_and_ranks_are_one_based():
    candidates = [(listing(i), {"a": (1.0, float(i))}) for i in range(5)]
    matches = rank({"a": (1.0, 0.0)}, candidates, top_n=2)
    assert [m.rank for m in matches] == [1, 2]
    assert [m.listing.position for m in matches] == [0, 1]


def test_candidate_missing_one_embedder():
    full, partial = listing(0), listing(1)
    crop = {"a": (1.0, 0.0), "b": (1.0, 0.0)}
    matches = rank(
        crop,
        [(full, {"a": (0.0, 1.0), "b": (0.0, 1.0)}), (partial, {"a": (1.0, 0.0)})],
    )
    by_listing = {m.listing: m for m in matches}
    assert by_listing[partial].score == 1 / 61
    assert abs(by_listing[full].score - (1 / 61 + 1 / 62)) < 1e-12
    assert matches[0].listing == full


def test_ties_break_by_position():
    late, early = listing(5), listing(2)
    same = {"a": (1.0, 0.0)}
    matches = rank(same, [(late, same), (early, same)])
    assert [m.listing for m in matches] == [early, late]


def test_empty_candidates():
    assert rank({"a": (1.0, 0.0)}, []) == ()


def _ranked_candidates(rankings):
    """Candidates whose vectors rank as `rankings` say: one best-first list of candidate indices per embedder."""
    count = len(rankings[0])
    names = [f"e{n}" for n in range(len(rankings))]
    vectors = [{} for _ in range(count)]
    for name, order in zip(names, rankings, strict=True):
        for rank, index in enumerate(order, start=1):
            angle = rank * 0.01
            vectors[index][name] = (math.cos(angle), math.sin(angle))
    crop = {name: (1.0, 0.0) for name in names}
    return crop, [(listing(i), vectors[i]) for i in range(count)]


# Candidate 0 ranks (1, 7, 2) and candidate 1 ranks (2, 1, 7): the same three terms,
# so the exact totals are equal, but summed in float they differ in the last bit
# (0.04744784801534369 against 0.0474478480153437), which would put 1 before 0.
_TIE_RANKINGS = [
    [0, 1, 2, 3, 4, 5, 6, 7],
    [1, 2, 3, 4, 5, 6, 0, 7],
    [2, 0, 3, 4, 5, 6, 1, 7],
]


def test_exact_ties_across_three_embedders_break_by_position():
    crop, candidates = _ranked_candidates(_TIE_RANKINGS)
    matches = rank(crop, candidates)
    order = [m.listing.position for m in matches]
    assert order.index(0) + 1 == order.index(1)
    assert matches[order.index(0)].score == matches[order.index(1)].score


def test_order_equals_core_fusion():
    from coolhunter_core.fusion import rrf

    crop, candidates = _ranked_candidates(_TIE_RANKINGS)
    matches = rank(crop, candidates)
    assert [m.listing.position for m in matches] == rrf(_TIE_RANKINGS)
