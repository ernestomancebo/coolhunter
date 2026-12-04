"""Segmentation strategies for the outfit pipeline: "whole" (the current one) and "person_first" (the alternative).

whole: segment the garments on the whole photo; association and dedupe tie them to the people (`associate`).

person_first: detect the people first (`person_masks`, the same detector as `whole`); for each person crop the photo to
that person's box expanded by PERSON_PAD (a fraction of the box width and height on each side, clamped to the photo),
run the garment segmenter on that crop, and paste each mask back into a full-photo mask. All the crop garments then go
through the EXISTING `associate.associate` ONCE with the full people list (splitting, ownership, plausible region,
proximity for bags, min share and margin behave as in `whole`). Keep rules, the only new part:
- a garment (or a piece of a split mask) from crop i is kept only when the association assigned it to person i; one
  assigned to another person is dropped, because that person's own crop produces it (this removes the neighbours'
  garments seen in the padded crop);
- a garment left unknown is kept as unknown, then de-duplicated ACROSS crops: same class and mask IoU >= DUP_IOU, the
  higher score stays;
- then `associate.dedupe` runs per person, exactly as in `whole`.
The result has the entry format of `associate`/`dedupe`, so `OutfitMatcher`, `outfit_build` and `outfit_score` take
either strategy.

Edge cases (design decisions, fixed a priori):
- no people detected: no crop exists, so person_first falls back to the whole-photo segmentation (everything is then
  unknown, as in `whole`) and says so in the notes; the same fallback applies when every crop was skipped;
- a person box under MIN_PERSON_SIDE px on either side: no crop, recorded in the notes;
- more than MAX_PEOPLE people: only the MAX_PEOPLE largest boxes (by area) are cropped, the cap is noted; the
  association still sees all the people;
- a person at the photo edge: the padded crop is clamped to the photo.
The constants are exported and not to be tuned on any photo.
"""

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

_EXPERIMENTS = Path(__file__).resolve().parents[1]
sys.path[:0] = [
    str(_EXPERIMENTS / "embedder_eval"),
    str(_EXPERIMENTS / "oceans_snaps"),
    str(Path(__file__).resolve().parent),
]
import associate
from queries import segmenter_queries, source_queries

STRATEGIES = ("whole", "person_first")
PERSON_PAD = 0.10  # each side of a person's box grows by this fraction of the box's width (x) or height (y)
MIN_PERSON_SIDE = 64  # px: a person box under this on either side gets no crop
MAX_PEOPLE = 8  # at most this many people (the largest boxes) are cropped


def crop_box(box, pad, shape):
    """(x1, y1, x2, y2) integer pixels of the box grown by `pad` of its width and height on each side, clamped to a
    photo of `shape` (height, width)."""
    x1, y1, x2, y2 = box
    dx, dy = (x2 - x1) * pad, (y2 - y1) * pad
    return (
        max(0, int(np.floor(x1 - dx))),
        max(0, int(np.floor(y1 - dy))),
        min(shape[1], int(np.ceil(x2 + dx))),
        min(shape[0], int(np.ceil(y2 + dy))),
    )


def whole_entries(segmenter, photo, people, conf=0.25, proximity=True, id_prefix=""):
    """The current pipeline: segment the whole photo, associate, dedupe. Garment ids are id_prefix + the query index."""
    queries = segmenter_queries(segmenter, [photo], conf)
    inputs = [
        {
            "id": f"{id_prefix}{n}",
            "class": q["our_class"],
            "mask": q["mask"],
            "score": q["score"],
        }
        for n, q in enumerate(queries)
    ]
    return associate.dedupe(associate.associate(inputs, people, proximity=proximity))


def _crops(people, shape, notes):
    """[(person index, crop box)] for the people that get a crop; skipped people and the cap go to `notes`."""
    order = sorted(
        range(len(people)),
        key=lambda i: (
            -(people[i]["box"][2] - people[i]["box"][0])
            * (people[i]["box"][3] - people[i]["box"][1]),
            i,
        ),
    )
    chosen = sorted(order[:MAX_PEOPLE])
    if len(people) > MAX_PEOPLE:
        notes.append(
            f"{len(people)} people detected: only the {MAX_PEOPLE} largest boxes were cropped "
            f"(people {', '.join(map(str, sorted(order[MAX_PEOPLE:])))} skipped)"
        )
    crops = []
    for i in chosen:
        x1, y1, x2, y2 = people[i]["box"]
        if min(x2 - x1, y2 - y1) < MIN_PERSON_SIDE:
            notes.append(
                f"person {i}: box {x2 - x1:.0f}x{y2 - y1:.0f} px is under {MIN_PERSON_SIDE} px, crop skipped"
            )
        else:
            crops.append((i, crop_box(people[i]["box"], PERSON_PAD, shape)))
    return crops


def _iou(a, b):
    union = np.count_nonzero(a | b)
    return np.count_nonzero(a & b) / union if union else 0.0


def person_first_entries(
    segmenter, photo, people, conf=0.25, proximity=True, id_prefix=""
):
    """(entries, notes) of the person-first strategy, see the module docstring."""
    with Image.open(photo) as handle:
        image = ImageOps.exif_transpose(handle).convert(
            "RGB"
        )  # upright, as the detectors read it
    shape = (image.height, image.width)
    for person in people:
        if person["mask"].shape != shape:
            raise ValueError(
                f"person mask shape {person['mask'].shape} does not match the photo {shape}"
            )
    notes = []
    crops = _crops(people, shape, notes)
    if not crops:
        notes.append(
            "no person detected: whole-photo segmentation used"
            if not people
            else "no person crop could be run: whole-photo segmentation used"
        )
        return whole_entries(
            segmenter, photo, people, conf, proximity, id_prefix
        ), notes
    inputs, source = [], {}
    for i, (x1, y1, x2, y2) in crops:
        for query in source_queries(
            segmenter, image.crop((x1, y1, x2, y2)), conf, photo
        ):
            mask = np.zeros(shape, dtype=bool)
            mask[y1:y2, x1:x2] = query["mask"]
            gid = f"{id_prefix}{len(inputs)}"
            source[gid] = i
            inputs.append(
                {
                    "id": gid,
                    "class": query["our_class"],
                    "mask": mask,
                    "score": query["score"],
                }
            )
    kept = []
    for entry in associate.associate(inputs, people, proximity=proximity):
        origin = source[entry["split_from"] or entry["id"]]
        if entry["status"] == "unknown" or entry["person"] == origin:
            kept.append(entry)
    return associate.dedupe(_dedupe_across_crops(kept, source)), notes


def _dedupe_across_crops(entries, source):
    """Drop an unknown entry that repeats a kept unknown one of another crop (same class, mask IoU >= DUP_IOU, the
    higher score stays; a tie keeps the earlier one)."""
    unknown = sorted(
        (e for e in entries if e["status"] == "unknown"), key=lambda e: -e["score"]
    )
    winners, dropped = [], set()
    for entry in unknown:
        origin = source[entry["split_from"] or entry["id"]]
        if any(
            w["class"] == entry["class"]
            and source[w["split_from"] or w["id"]] != origin
            and _iou(w["mask"], entry["mask"]) >= associate.DUP_IOU
            for w in winners
        ):
            dropped.add(entry["id"])
        else:
            winners.append(entry)
    return [e for e in entries if e["id"] not in dropped]


def segment_photo(
    strategy, segmenter, photo, people, conf=0.25, proximity=True, id_prefix=""
):
    """(entries, notes) after segmentation, association and dedupe for `strategy` ("whole" or "person_first").

    `people` is the output of `person_masks` for the photo. Entries are those of `associate.dedupe`; garment ids are
    id_prefix + a number. Notes are strings about what the strategy did (empty for "whole").
    """
    if strategy == "whole":
        return whole_entries(segmenter, photo, people, conf, proximity, id_prefix), []
    if strategy == "person_first":
        return person_first_entries(
            segmenter, photo, people, conf, proximity, id_prefix
        )
    raise ValueError(
        f"unknown segmentation strategy {strategy!r}: one of {', '.join(STRATEGIES)}"
    )
