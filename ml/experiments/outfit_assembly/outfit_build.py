"""Build the data for hand-labelling which person wears each garment, plus the predictions to score against.

For every chosen snap: the photo, one RGBA overlay mask per detected garment instance and per piece of a split
garment mask (instances are labelled individually, paired classes are not grouped), one white person mask per detected
person, data.json (what the labelling page reads: people boxes and masks, garments, never a prediction) and
predictions.json ({garment_id: {"person", "status", "share", "split_from"}} from `associate` and `dedupe`, kept apart
and never served). No retrieval: only the segmenter, the person segmenter and the association rule run.
"""

import json
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image

_EXPERIMENTS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(_EXPERIMENTS / "embedder_eval"), str(_EXPERIMENTS / "oceans_snaps")]
import associate
from person_masks import person_masks
from queries import segmenter_queries

OVERLAY = (255, 215, 0, 150)  # RGBA of a garment overlay; everything outside the mask is transparent
PERSON = (255, 255, 255, 255)  # person masks are white: the page tints them with the person's colour


def select_snaps(photos_dir, subsets, subset):
    """main.jpg paths of the snaps in `subset` (single, multi or all; subsets is {snap id: subset}), numeric order."""
    photos = sorted(Path(photos_dir).glob("*/main.jpg"), key=lambda p: int(p.parent.name))
    if subset == "all":
        return photos
    untagged = [p.parent.name for p in photos if p.parent.name not in subsets]
    if untagged:
        raise SystemExit(f"snaps missing from people.jsonl (re-run `just oceans-people`): {', '.join(untagged)}")
    return [p for p in photos if subsets[p.parent.name] == subset]


def _box(mask):
    rows = np.flatnonzero(mask.any(axis=1))
    if rows.size == 0:
        return None
    cols = np.flatnonzero(mask.any(axis=0))
    return [int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1]


def _write_mask(mask, path, colour=OVERLAY):
    pixels = np.zeros((*mask.shape, 4), dtype=np.uint8)
    pixels[mask] = colour
    Image.fromarray(pixels, "RGBA").save(path)


def refuse_if_labelled(out, force=False):
    """Stop when `out` already holds labels: rebuilding changes the garment ids, so they would no longer match."""
    if (Path(out) / "assignments.json").exists() and not force:
        raise SystemExit(f"{Path(out) / 'assignments.json'} already exists: move it away first (a rebuild changes the "
                         "garment ids, so the labels would not match), or pass --force to build anyway")


def build(photos, segmenter, person_model, out, person_conf=0.3, seg_conf=0.25, force=False):
    """Write photos/, masks/, data.json and predictions.json under `out` (previous ones are replaced); returns the snap count.

    Refuses (SystemExit) when `out` holds assignments.json, unless `force`.
    """
    out = Path(out)
    refuse_if_labelled(out, force)
    for folder in ("photos", "masks"):
        shutil.rmtree(out / folder, ignore_errors=True)
        (out / folder).mkdir(parents=True)
    snaps, predictions = [], {}
    for photo in photos:
        snap = Path(photo).parent.name
        with Image.open(photo) as handle:
            width, height = handle.size
        shutil.copyfile(photo, out / "photos" / f"{snap}.jpg")
        queries = segmenter_queries(segmenter, [photo], seg_conf)
        people = person_masks(person_model, photo, person_conf)
        inputs = [{"id": f"{snap}-{n}", "class": q["our_class"], "mask": q["mask"], "score": q["score"]}
                  for n, q in enumerate(queries)]
        garments = []
        for entry in associate.dedupe(associate.associate(inputs, people)):
            _write_mask(entry["mask"], out / "masks" / f"{entry['id']}.png")
            garments.append({"garment_id": entry["id"], "class": entry["class"], "mask": f"masks/{entry['id']}.png",
                             "box": _box(entry["mask"])})
            predictions[entry["id"]] = {"person": entry["person"], "status": entry["status"], "share": entry["share"],
                                        "split_from": entry["split_from"]}
        listed = []
        for n, person in enumerate(people):
            _write_mask(person["mask"], out / "masks" / f"{snap}-person{n}.png", PERSON)
            listed.append({"index": n, "box": [float(v) for v in person["box"]], "mask": f"masks/{snap}-person{n}.png"})
        snaps.append({"snap": snap, "photo": f"photos/{snap}.jpg", "width": width, "height": height, "people": listed,
                      "garments": garments})
    (out / "data.json").write_text(json.dumps({"snaps": snaps}, indent=2))
    (out / "predictions.json").write_text(json.dumps(predictions, indent=2))
    return len(snaps)
