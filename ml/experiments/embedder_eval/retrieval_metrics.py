"""Retrieval metrics over one ranked list and a set of relevant ids: Recall@K, hit@K, mAP@K and NDCG@K.

Duplicates in a ranked list count once (the first occurrence). Metrics that need relevant items return None
when there are none.
"""

import math
import random
import zlib

import eval_a  # sets the OpenMP environment before faiss and torch load
import numpy as np
from index import search
from PIL import Image


def _top(ranked, k):
    """The first k distinct ids of the ranking, in order."""
    return list(dict.fromkeys(ranked))[:k]


def recall_at_k(ranked, relevant, k):
    """Share of the relevant ids found in the top k; None when there are no relevant ids."""
    if not relevant:
        return None
    return len(set(_top(ranked, k)) & set(relevant)) / len(relevant)


def hit_at_k(ranked, relevant, k):
    """1.0 if any relevant id is in the top k, else 0.0."""
    return 1.0 if set(_top(ranked, k)) & set(relevant) else 0.0


def average_precision_at_k(ranked, relevant, k):
    """Sum of precision at each relevant hit within the top k, over min(len(relevant), k); None without relevant ids."""
    if not relevant:
        return None
    hits, total = 0, 0.0
    for position, item in enumerate(_top(ranked, k), 1):
        if item in relevant:
            hits += 1
            total += hits / position
    return total / min(len(relevant), k)


def ndcg_at_k(ranked, relevant, k):
    """Binary-gain NDCG with a log2(i + 1) discount; the ideal DCG places min(len(relevant), k) hits first."""
    if not relevant:
        return None
    dcg = sum(1 / math.log2(position + 1) for position, item in enumerate(_top(ranked, k), 1) if item in relevant)
    ideal = sum(1 / math.log2(position + 1) for position in range(1, min(len(relevant), k) + 1))
    return dcg / ideal


def summarise(rankings, relevants, ks=(1, 5, 10)):
    """Mean recall, hit, map and ndcg per k over the queries that have relevant ids, plus how many were used."""
    used = [(ranked, set(relevant)) for ranked, relevant in zip(rankings, relevants, strict=True) if relevant]
    out = {}
    for k in ks:
        values = {
            "recall": [recall_at_k(r, rel, k) for r, rel in used],
            "hit": [hit_at_k(r, rel, k) for r, rel in used],
            "map": [average_precision_at_k(r, rel, k) for r, rel in used],
            "ndcg": [ndcg_at_k(r, rel, k) for r, rel in used],
        }
        out[k] = {name: float(np.mean(found)) if found else None for name, found in values.items()}
        out[k]["queries"] = len(used)
    return out


def perturbation_retrieval(embedder, rows, index, n=500, seed=0, ks=(1, 5, 10)):
    """Search with perturbed catalog images, class-filtered like production, and score two relevance definitions.

    The query's own row stays in the ranking. `exact`: relevant is the own row only (product identity, pessimistic
    because the catalog has near-duplicate products). `style`: relevant is every other row with the same
    article_type and colour, and the own row is dropped from that ranking. Queries whose row has no class are skipped.
    """
    eligible = [i for i, row in enumerate(rows) if row["article_type"] and row["colour"]]
    rng = random.Random(seed)
    chosen = eligible if len(eligible) <= n else rng.sample(eligible, n)
    chosen = [i for i in chosen if rows[i]["our_class"]]
    by_class, by_style = {}, {}
    for position, row in enumerate(rows):
        if row["our_class"]:
            by_class.setdefault(row["our_class"], []).append(position)
        if row["article_type"] and row["colour"]:
            by_style.setdefault((row["article_type"], row["colour"]), set()).add(position)
    top = max(ks)
    exact_rankings, style_rankings, style_relevant = [], [], []
    for start in range(0, len(chosen), 64):
        batch = chosen[start : start + 64]
        images = []
        for i in batch:
            with Image.open(rows[i]["path"]) as source:
                source.load()
                images.append(eval_a.perturb(source, zlib.crc32(str(rows[i]["id"]).encode())))
        vectors = embedder.embed(images)
        for i, vector in zip(batch, vectors, strict=True):
            found, _ = search(index, vector[None, :], top + 1, subset=by_class[rows[i]["our_class"]])
            ranking = [int(j) for j in found[0] if j >= 0]
            exact_rankings.append(ranking[:top])
            style_rankings.append([j for j in ranking if j != i][:top])
            style_relevant.append(by_style[(rows[i]["article_type"], rows[i]["colour"])] - {i})
    return {
        "exact": summarise(exact_rankings, [{i} for i in chosen], ks),
        "style": summarise(style_rankings, style_relevant, ks),
    }
