"""Experiment A: how well retrieval keeps the garment type, and how stable it is under perturbation."""

import random
import zlib

import index as _index  # noqa: F401  (sets the OpenMP environment before faiss and torch load)
import numpy as np
from index import search
from PIL import Image, ImageEnhance, ImageFilter


def type_agreement(index, catalog_classes, query_vecs, query_classes, ks=(1, 5, 10), filtered=True):
    """Mean share of the top-k with the query's class; filtered shares use the filled slots, unusable queries are skipped."""
    query_vecs = np.asarray(query_vecs, dtype=np.float32)
    by_class = {}
    for row, name in enumerate(catalog_classes):
        if name is not None:
            by_class.setdefault(name, []).append(row)
    usable = [q for q, name in enumerate(query_classes) if name in by_class]
    if not usable:
        return {k: None for k in ks}
    top = max(ks)
    shares = {k: [] for k in ks}
    for q in usable:
        name = query_classes[q]
        subset = by_class[name] if filtered else None
        indices, _ = search(index, query_vecs[q : q + 1], top, subset=subset)
        hits = [bool(i >= 0 and catalog_classes[i] == name) for i in indices[0]]
        filled = [i >= 0 for i in indices[0]]
        for k in ks:
            denominator = sum(filled[:k]) if filtered else k
            shares[k].append(sum(hits[:k]) / denominator)
    return {k: float(np.mean(shares[k])) for k in ks}


def type_agreement_by_class(index, catalog_classes, query_vecs, query_classes, ks=(1, 5, 10), filtered=True):
    """type_agreement computed separately for the queries of each class: {class: {k: share or None}}."""
    query_vecs = np.asarray(query_vecs, dtype=np.float32)
    positions = {}
    for q, name in enumerate(query_classes):
        positions.setdefault(name, []).append(q)
    return {
        name: type_agreement(index, catalog_classes, query_vecs[found], [name] * len(found), ks, filtered)
        for name, found in positions.items()
    }


def perturb(image, seed):
    """Random 80-95% crop, Gaussian blur and colour jitter, deterministic per seed; returns RGB."""
    rng = random.Random(seed)
    image = image.convert("RGB")
    width, height = image.size
    crop_w = max(1, round(width * rng.uniform(0.80, 0.95)))
    crop_h = max(1, round(height * rng.uniform(0.80, 0.95)))
    left = rng.randint(0, width - crop_w)
    top = rng.randint(0, height - crop_h)
    image = image.crop((left, top, left + crop_w, top + crop_h))
    image = image.filter(ImageFilter.GaussianBlur(rng.uniform(0.5, 1.5)))
    for enhancer in (ImageEnhance.Brightness, ImageEnhance.Contrast, ImageEnhance.Color):
        image = enhancer(image).enhance(rng.uniform(0.8, 1.2))
    return image


def perturbation_test(embedder, rows, index, n=500, seed=0, ks=(1, 5, 10)):
    """Search with perturbed catalog images; share of neighbours (own row removed) sharing type and colour."""
    eligible = [i for i, row in enumerate(rows) if row["article_type"] and row["colour"]]
    rng = random.Random(seed)
    chosen = eligible if len(eligible) <= n else rng.sample(eligible, n)
    top = max(ks)
    neighbours = []
    for start in range(0, len(chosen), 64):
        images = []
        for i in chosen[start : start + 64]:
            with Image.open(rows[i]["path"]) as source:
                source.load()
                images.append(perturb(source, zlib.crc32(str(rows[i]["id"]).encode())))
        vectors = embedder.embed(images)
        indices, _ = search(index, vectors, top + 1)
        for i, found in zip(chosen[start : start + 64], indices):
            neighbours.append([int(j) for j in found if j >= 0 and j != i])
    out = {"type": {}, "colour": {}, "n": len(chosen)}
    for key, field in (("type", "article_type"), ("colour", "colour")):
        for k in ks:
            shares = []
            for i, found in zip(chosen, neighbours):
                taken = found[:k]
                if taken:
                    shares.append(sum(rows[j][field] == rows[i][field] for j in taken) / len(taken))
            out[key][k] = float(np.mean(shares)) if shares else None
    return out
