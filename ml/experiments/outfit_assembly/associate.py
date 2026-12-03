"""Associate segmented garments with detected people using person boxes only (no pose).

A garment goes to a person when its mask lies mostly inside that person's box and its centroid sits at a plausible
height of the body for its class. When the evidence is weak or ambiguous the garment is left unknown: a wrong
person is worse than no person. The thresholds are fixed a priori and not tuned.

garment: {"class": str, "mask": bool HxW ndarray, "score": float}; person: {"box": [x1, y1, x2, y2] px, "conf": float}.
"""

import numpy as np

MIN_SHARE = 0.6
MARGIN = 0.15

# class -> (low, high) allowed range of the mask centroid height down the person's box (0 top edge, 1 bottom edge)
REGIONS = {
    "headwear": (-0.10, 0.25),
    "sunglasses": (0.00, 0.30),
    "scarf/tie": (0.10, 0.45),
    "top": (0.10, 0.65),
    "outer": (0.10, 0.75),
    "dress": (0.15, 0.90),
    "bag": (0.20, 0.95),
    "belt": (0.35, 0.65),
    "pants": (0.40, 0.95),
    "skirt": (0.40, 0.90),
    "shorts": (0.40, 0.80),
    "footwear": (0.75, 1.05),
}

# class -> body-region group reported in the response
REGION_GROUP = {
    "headwear": "head",
    "sunglasses": "head",
    "scarf/tie": "upper",
    "top": "upper",
    "outer": "upper",
    "dress": "full",
    "bag": "accessory",
    "belt": "accessory",
    "pants": "lower",
    "skirt": "lower",
    "shorts": "lower",
    "footwear": "feet",
}

_EPS = 1e-9  # float slack so a value exactly on a threshold passes


def share(mask, box):
    """Area of the mask inside the box divided by the whole mask area (0 for an empty mask); pixels count by centre."""
    mask = np.asarray(mask, dtype=bool)
    total = int(mask.sum())
    if total == 0:
        return 0.0
    rows, cols = np.nonzero(mask)
    x1, y1, x2, y2 = box
    inside = (cols + 0.5 >= x1) & (cols + 0.5 < x2) & (rows + 0.5 >= y1) & (rows + 0.5 < y2)
    return float(inside.sum()) / total


def _centroid_height(mask, box):
    """Mask centroid height down the box (0 top, 1 bottom), or None for a box without height."""
    top, bottom = box[1], box[3]
    if bottom <= top:
        return None
    rows = np.nonzero(np.asarray(mask, dtype=bool))[0]
    return (float(rows.mean()) + 0.5 - top) / (bottom - top)


def _unknown(reason, best=0.0):
    return {"person": None, "status": "unknown", "share": best, "reason": reason}


def _one(garment, people, min_share, margin):
    mask = garment["mask"]
    if not np.asarray(mask, dtype=bool).any():
        return _unknown("empty mask")
    shares = [share(mask, p["box"]) for p in people]
    best_any = max(shares, default=0.0)
    if best_any <= 0.0:
        return _unknown("no person contains it")
    low, high = REGIONS.get(garment["class"], (1.0, 0.0))
    candidates = []
    for n, p in enumerate(people):
        height = _centroid_height(mask, p["box"])
        if shares[n] > 0.0 and height is not None and low - _EPS <= height <= high + _EPS:
            candidates.append((shares[n], n))
    if not candidates:
        return _unknown("implausible region", best_any)
    candidates.sort(key=lambda c: (-c[0], c[1]))
    best, person = candidates[0]
    if best < min_share - _EPS:
        return _unknown("no person contains it", best)
    if len(candidates) > 1 and best - candidates[1][0] < margin - _EPS:
        return _unknown("too close to call", best)
    return {"person": person, "status": "assigned", "share": best, "reason": "inside the box at a plausible height"}


def associate(garments, people, min_share=MIN_SHARE, margin=MARGIN):
    """One result per garment, in order: {"person": index | None, "status": "assigned" | "unknown", "share", "reason"}."""
    return [_one(garment, people, min_share, margin) for garment in garments]


def dedupe(garments, results):
    """One garment per class per person: the highest score keeps `assigned`, the others become `duplicate`."""
    out = [dict(result) for result in results]
    keep = {}
    for n, (garment, result) in enumerate(zip(garments, results, strict=True)):
        if result["status"] != "assigned":
            continue
        slot = (result["person"], garment["class"])
        if slot not in keep or garment["score"] > garments[keep[slot]]["score"]:
            keep[slot] = n
    for n, (garment, result) in enumerate(zip(garments, results, strict=True)):
        if result["status"] == "assigned" and keep[(result["person"], garment["class"])] != n:
            out[n]["status"] = "duplicate"
            out[n]["reason"] = f"a more confident {garment['class']} is already assigned to this person"
    return out
