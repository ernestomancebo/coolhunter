"""Associate segmented garments with detected people using person instance masks (no pose).

Every pixel is owned by the one person whose mask covers it; pixels covered by two or more people are contested
(owned by nobody) and pixels covered by none are unowned. A garment goes to the person who owns most of its pixels
when that person's body region fits the garment's class. A single garment mask that spans two people (one pants mask
over two adjacent people) is split into one piece per person. When the evidence is weak or ambiguous the garment
is left unknown: a wrong person is worse than no person. The thresholds were fixed a priori and not tuned.

garment: {"class": str, "mask": bool HxW ndarray, "score": float, optional "id": str};
person: {"box": [x1, y1, x2, y2] px, "conf": float, "mask": bool HxW ndarray}.
"""

import cv2
import numpy as np

MIN_SHARE = 0.6
MARGIN = 0.15
SPLIT_SHARE = 0.25  # a person owning at least this share of a garment (and MIN_PIECE_AREA px of it) gets a piece
MIN_PIECE_AREA = 400  # pixels

# classes worn in pairs: a person's instances of these are one item in the response, not duplicates
PAIRED = frozenset({"footwear"})

# dedupe, fixed a priori then revised after hand-checking 9 duplicate groups (see the plan's Decisions)
DUP_IOU = 0.5  # two instances of one class and person with a mask IoU of at least this are the same garment
NEST_SHARE = 0.5  # else, intersection over the smaller mask of at least this: one sits inside the other

# proximity, fixed a priori from the principle that a carried bag hangs outside its owner's mask (see the plan's Decisions)
PROXIMITY_CLASSES = frozenset({"bag"})
PROX_MAX = 0.08  # a bag within this fraction of a person's box height of that person's mask may be theirs
PROX_MARGIN = 0.04  # the nearest such person must beat the second nearest by this much (same unit)
PROXIMITY_ASSIGNED = "carried item near this person (proximity)"
PROXIMITY_TIE = "too close to call (proximity)"

UNOWNED, CONTESTED = -1, -2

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


def ownership(people, shape):
    """HxW int array: the index of the one person whose mask covers the pixel, CONTESTED for two or more, else UNOWNED."""
    count = np.zeros(shape, dtype=np.int32)
    owner = np.full(shape, UNOWNED, dtype=np.int32)
    for n, person in enumerate(people):
        mask = np.asarray(person["mask"], dtype=bool)
        if mask.shape != tuple(shape):
            raise ValueError(
                f"person mask shape {mask.shape} does not match the garment shape {tuple(shape)}"
            )
        count += mask
        owner[mask] = n
    owner[count > 1] = CONTESTED
    return owner


def _plausible(cls, mask, box):
    """Whether the mask centroid height down the box (0 top edge, 1 bottom edge) lies in the class's REGIONS range."""
    top, bottom = box[1], box[3]
    if bottom <= top:
        return False
    low, high = REGIONS.get(cls, (1.0, 0.0))
    rows = np.nonzero(mask)[0]
    height = (float(rows.mean()) + 0.5 - top) / (bottom - top)
    return low - _EPS <= height <= high + _EPS


def _gap(mask, person_mask, height):
    """Smallest pixel gap from `mask` to the person's mask over the person's box height: 0 when they touch or overlap."""
    person_mask = np.asarray(person_mask, dtype=bool)
    if not person_mask.any() or height <= 0:
        return float("inf")
    dist = cv2.distanceTransform(
        (~person_mask).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE
    )
    return (
        max(float(dist[mask].min()) - 1.0, 0.0) / height
    )  # adjacent pixels are 1 apart centre to centre, and touch


def _proximity(garment, gid, mask, people, best):
    """The proximity verdict for a bag no person owns by pixels: one entry (assigned, or unknown when tied or out of range)."""
    near = []
    for i, p in enumerate(people):
        box = p["box"]
        gap = _gap(mask, p["mask"], box[3] - box[1])
        if gap <= PROX_MAX + _EPS and _plausible(garment["class"], mask, box):
            near.append((gap, i))
    near.sort()
    if not near:
        return _unknown(garment, gid, mask, "no person owns it", best)
    if len(near) > 1 and near[1][0] - near[0][0] < PROX_MARGIN - _EPS:
        out = _unknown(garment, gid, mask, PROXIMITY_TIE, best)
        out[0]["distance"] = near[0][0]
        return out
    gap, person = near[0]
    out = [
        _entry(garment, gid, mask, None, person, "assigned", best, PROXIMITY_ASSIGNED)
    ]
    out[0]["distance"] = gap
    return out


def _entry(garment, gid, mask, split_from, person, status, share, reason):
    return {
        "id": gid,
        "split_from": split_from,
        "class": garment["class"],
        "mask": mask,
        "score": garment["score"],
        "person": person,
        "status": status,
        "share": share,
        "reason": reason,
    }


def _unknown(garment, gid, mask, reason, best=0.0):
    return [_entry(garment, gid, mask, None, None, "unknown", best, reason)]


def _centre_x(mask):
    return float(np.nonzero(mask)[1].mean()) if mask.any() else 0.0


def _split(garment, gid, mask, owner, shares, pieces, people):
    # Piece ids number the pieces left to right, never by person index: the labelling page shows the ids and must not
    # reveal which person the model gave a piece to.
    cut = sorted(
        ((mask & (owner == i), i) for i in pieces),
        key=lambda pair: (_centre_x(pair[0]), pair[1]),
    )
    out = []
    for k, (piece, i) in enumerate(cut):
        if _plausible(garment["class"], piece, people[i]["box"]):
            out.append(
                _entry(
                    garment,
                    f"{gid}-s{k}",
                    piece,
                    gid,
                    i,
                    "assigned",
                    shares[i],
                    "a piece of a mask spanning several people, owned by this person",
                )
            )
        else:
            out.append(
                _entry(
                    garment,
                    f"{gid}-s{k}",
                    piece,
                    gid,
                    None,
                    "unknown",
                    shares[i],
                    "implausible region",
                )
            )
    return out


def _one(
    garment,
    n,
    owner,
    people,
    min_share,
    margin,
    split_share,
    min_piece_area,
    proximity=False,
):
    gid = str(garment.get("id", n))
    mask = np.asarray(garment["mask"], dtype=bool)
    total = int(mask.sum())
    if total == 0:
        return _unknown(garment, gid, mask, "empty mask")
    owners = owner[mask]
    areas = [int((owners == i).sum()) for i in range(len(people))]
    shares = [area / total for area in areas]
    pieces = [
        i
        for i, (s, a) in enumerate(zip(shares, areas, strict=True))
        if s >= split_share - _EPS and a >= min_piece_area
    ]
    if len(pieces) >= 2:
        return _split(garment, gid, mask, owner, shares, pieces, people)
    best_any = max(shares, default=0.0)
    near = proximity and garment["class"] in PROXIMITY_CLASSES
    if best_any <= 0.0:
        return (
            _proximity(garment, gid, mask, people, 0.0)
            if near
            else _unknown(garment, gid, mask, "no person owns it")
        )
    candidates = sorted(
        (
            (shares[i], i)
            for i in range(len(people))
            if shares[i] > 0.0 and _plausible(garment["class"], mask, people[i]["box"])
        ),
        key=lambda c: (-c[0], c[1]),
    )
    if not candidates:
        return _unknown(garment, gid, mask, "implausible region", best_any)
    best, person = candidates[0]
    if best < min_share - _EPS:
        return (
            _proximity(garment, gid, mask, people, best)
            if near
            else _unknown(garment, gid, mask, "no person owns it", best)
        )
    if len(candidates) > 1 and best - candidates[1][0] < margin - _EPS:
        return _unknown(garment, gid, mask, "too close to call", best)
    return [
        _entry(
            garment,
            gid,
            mask,
            None,
            person,
            "assigned",
            best,
            "owned by this person at a plausible height",
        )
    ]


def associate(
    garments,
    people,
    min_share=MIN_SHARE,
    margin=MARGIN,
    split_share=SPLIT_SHARE,
    min_piece_area=MIN_PIECE_AREA,
    proximity=True,
):
    """The garment instances after association, in order: a garment that is split gives one entry per person piece.

    An entry is {"id", "split_from" (parent id or None), "class", "mask", "score", "person" (index or None),
    "status" ("assigned" | "unknown"), "share", "reason"}. The id is the garment's "id" (else its index), plus
    "-s<k>" for a piece (k counts the pieces left to right, so the id does not reveal the person).

    With `proximity`, a PROXIMITY_CLASSES garment (bag) that no person reached MIN_SHARE of is tied to the person whose
    mask it hangs next to (see `_proximity`); such an entry also has "distance" (gap over the person's box height).
    Every other entry, and every entry with proximity=False, is exactly the pixel-share result with no "distance".
    """
    if not garments:
        return []
    owner = ownership(people, np.asarray(garments[0]["mask"]).shape)
    out = []
    for n, garment in enumerate(garments):
        out += _one(
            garment,
            n,
            owner,
            people,
            min_share,
            margin,
            split_share,
            min_piece_area,
            proximity,
        )
    return out


def _area(mask):
    return int(np.count_nonzero(mask))


def _verdict(candidate, kept):
    """How `candidate` relates to the kept entry `kept`: ("dup", iou), ("nested_in", share) when the candidate is the
    smaller (or equal) one, ("contains", share) when it is the larger one, else None (distinct)."""
    a, b = (
        np.asarray(candidate["mask"], dtype=bool),
        np.asarray(kept["mask"], dtype=bool),
    )
    inter = _area(a & b)
    area_a, area_b = _area(a), _area(b)
    union = area_a + area_b - inter
    if union and inter / union >= DUP_IOU - _EPS:
        return "dup", inter / union
    smaller = min(area_a, area_b)
    if smaller and inter / smaller >= NEST_SHARE - _EPS:
        return ("contains" if area_a > area_b else "nested_in"), inter / smaller
    return None


def dedupe(entries, paired=PAIRED):
    """Drop repeated detections of one garment: same class, same person, `assigned` entries only.

    Within each (person, class) the entries are processed by descending score (ties by id). Each is compared with the
    ones already kept:
    - mask IoU >= DUP_IOU with a kept one: the same garment detected twice; the kept (higher-scoring) one stays and
      the candidate becomes `duplicate`.
    - else, intersection / smaller area >= NEST_SHARE (one mostly inside the other): the larger of the two stays; a
      larger candidate replaces the kept one(s) nested in it, which become `duplicate`.
    - else the two are distinct and both stay `assigned`. This relaxes "one garment per class per person": a person
      can hold several same-class items when their masks hardly overlap.
    Classes in `paired` (footwear) are exempt: a person's several instances stay assigned. Unknown entries are never
    touched and never block another. Returns copies in the input order.
    """
    out = [dict(entry) for entry in entries]
    slots = {}
    for n, entry in enumerate(entries):
        if entry["status"] == "assigned" and entry["class"] not in paired:
            slots.setdefault((entry["person"], entry["class"]), []).append(n)
    for members in slots.values():
        kept = []
        for n in sorted(
            members, key=lambda m: (-entries[m]["score"], str(entries[m]["id"]))
        ):
            cand = entries[n]
            verdicts = [(k, _verdict(cand, entries[k])) for k in kept]
            loser = next(
                ((k, v) for k, v in verdicts if v and v[0] in ("dup", "nested_in")),
                None,
            )
            if loser is not None:
                k, (kind, value) = loser
                win = entries[k]["id"]
                out[n]["status"] = "duplicate"
                if kind == "dup":
                    out[n]["reason"] = (
                        f"duplicate of {win}: same {cand['class']} detected twice (mask IoU "
                        f"{value:.2f}), the more confident one is kept"
                    )
                else:
                    out[n]["reason"] = (
                        f"nested in {win}: {value:.0%} of this {cand['class']} lies inside a larger "
                        "one of this person, the larger one is kept"
                    )
                continue
            for k, v in verdicts:
                if v and v[0] == "contains":
                    out[k]["status"] = "duplicate"
                    out[k]["reason"] = (
                        f"nested in {cand['id']}: {v[1]:.0%} of this {cand['class']} lies inside a "
                        "larger one of this person, the larger one is kept"
                    )
            kept = [k for k, v in verdicts if not (v and v[0] == "contains")] + [n]
    return out
