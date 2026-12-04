"""Reciprocal rank fusion of the rankings of several embedders, and the fused class-filtered search of one query."""

from fractions import Fraction

from coolhunter_core.index import search

FUSED = "rrf"  # the name the fused ranking goes by next to the embedders
INPUTS = ("dinov2", "fashionclip")  # the models whose rankings rrf fuses
DEPTH = 50  # results per model that enter the fusion
RRF_K = 60


def rrf_scored(rankings, k=RRF_K):
    """(row, fused score) pairs by descending fused score; `rankings` are lists of row indices, best first.

    The fused score of a row is the sum of 1 / (k + rank) over the lists that contain it (rank 1 is the first).
    Ties go to the lower row index. Scores are exact fractions, so near equal sums are never lost to rounding.
    """
    scores = {}
    for ranking in rankings:
        for rank, row in enumerate(ranking, 1):
            scores[row] = scores.get(row, 0) + Fraction(1, k + rank)
    return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))


def rrf(rankings, k=RRF_K):
    """Rows by descending fused score (see rrf_scored)."""
    return [row for row, _ in rrf_scored(rankings, k)]


def deep_lists(embedder_indexes, queries_vecs, subset, depth=DEPTH):
    """{name: row indices, best first} of one query: each model searches only the rows in `subset` down to `depth`.

    `embedder_indexes` and `queries_vecs` are {name: index} and {name: (1, d) vector of the query in that model's space}.
    """
    lists = {}
    for name, index in embedder_indexes.items():
        found, _ = search(index, queries_vecs[name], depth, subset=subset)
        lists[name] = [int(row) for row in found[0] if row >= 0]
    return lists


def fused_top(embedder_indexes, queries_vecs, subset, depth=DEPTH, top=10, k=RRF_K):
    """The first `top` row indices of one query's fused ranking; the deep lists are fused, not just their heads."""
    return rrf(
        list(deep_lists(embedder_indexes, queries_vecs, subset, depth).values()), k=k
    )[:top]
