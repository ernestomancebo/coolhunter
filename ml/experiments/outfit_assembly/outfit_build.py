"""Build the data for hand-labelling which person wears each garment, plus the predictions to score against.

For every chosen snap: the photo, one RGBA overlay mask per detected garment instance and per piece of a split
garment mask (instances are labelled individually, paired classes are not grouped), one white person mask per detected
person, data.json (what the labelling page reads: people boxes and masks, garments, never a prediction) and
predictions.json ({garment_id: {"person", "status", "share", "split_from"}} from `associate` and `dedupe`, kept apart
and never served). No retrieval: only the segmenter, the person segmenter and the association rule run.
"""

import json
import os
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

_EXPERIMENTS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(_EXPERIMENTS / "embedder_eval"), str(_EXPERIMENTS / "oceans_snaps")]
import person_first
from person_masks import person_masks

OVERLAY = (
    255,
    215,
    0,
    150,
)  # RGBA of a garment overlay; everything outside the mask is transparent
PERSON = (
    255,
    255,
    255,
    255,
)  # person masks are white: the page tints them with the person's colour


def select_snaps(photos_dir, subsets, subset):
    """main.jpg paths of the snaps in `subset` (single, multi or all; subsets is {snap id: subset}), numeric order."""
    photos = sorted(
        Path(photos_dir).glob("*/main.jpg"), key=lambda p: int(p.parent.name)
    )
    if subset == "all":
        return photos
    untagged = [p.parent.name for p in photos if p.parent.name not in subsets]
    if untagged:
        raise SystemExit(
            f"snaps missing from people.jsonl (re-run `just oceans-people`): {', '.join(untagged)}"
        )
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
        raise SystemExit(
            f"{Path(out) / 'assignments.json'} already exists: move it away first (a rebuild changes the "
            "garment ids, so the labels would not match), or pass --force to build anyway"
        )


def build(
    photos,
    segmenter,
    person_model,
    out,
    person_conf=0.3,
    seg_conf=0.25,
    force=False,
    proximity=True,
    strategy="whole",
):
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
        shutil.copyfile(photo, out / "photos" / f"{snap}.jpg")
        entry, found = process_photo(
            snap,
            out / "photos" / f"{snap}.jpg",
            segmenter,
            person_model,
            out,
            person_conf,
            seg_conf,
            proximity,
            strategy,
        )
        snaps.append(entry)
        predictions.update(found)
    (out / "data.json").write_text(json.dumps({"snaps": snaps}, indent=2))
    (out / "predictions.json").write_text(json.dumps(predictions, indent=2))
    return len(snaps)


def process_photo(
    snap,
    stored,
    segmenter,
    person_model,
    out,
    person_conf=0.3,
    seg_conf=0.25,
    proximity=True,
    strategy="whole",
):
    """Segment (by `strategy`, see person_first), find people, associate and dedupe the stored photo; write its masks
    under out/masks. The strategy's notes are not stored: data.json and predictions.json keep their schema.

    Returns (the snap's data.json entry, {garment_id: prediction}). Width and height come from `stored`.
    """
    with Image.open(stored) as handle:
        width, height = handle.size
    people = person_masks(person_model, stored, person_conf)
    found, _ = person_first.segment_photo(
        strategy, segmenter, stored, people, seg_conf, proximity, f"{snap}-"
    )
    garments, predictions = [], {}
    for entry in found:
        _write_mask(entry["mask"], out / "masks" / f"{entry['id']}.png")
        garments.append(
            {
                "garment_id": entry["id"],
                "class": entry["class"],
                "mask": f"masks/{entry['id']}.png",
                "box": _box(entry["mask"]),
            }
        )
        predictions[entry["id"]] = {
            "person": entry["person"],
            "status": entry["status"],
            "share": entry["share"],
            "split_from": entry["split_from"],
        }
        if (
            "distance" in entry
        ):  # only a proximity decision has one; predictions.json only, never the labelling page
            predictions[entry["id"]]["distance"] = entry["distance"]
    listed = []
    for n, person in enumerate(people):
        _write_mask(person["mask"], out / "masks" / f"{snap}-person{n}.png", PERSON)
        listed.append(
            {
                "index": n,
                "box": [float(v) for v in person["box"]],
                "mask": f"masks/{snap}-person{n}.png",
            }
        )
    entry = {
        "snap": snap,
        "photo": f"photos/{snap}.jpg",
        "width": width,
        "height": height,
        "people": listed,
        "garments": garments,
    }
    return entry, predictions


def _write_json_atomic(path, value):
    """Write JSON through a temp file in the same folder and os.replace it: a server reading per request never sees half a file."""
    temp = path.with_name(path.name + ".tmp")
    try:
        temp.write_text(json.dumps(value, indent=2))
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def store_upright(photo, stored):
    """Save `photo` as an upright (EXIF orientation applied) JPEG without metadata (no GPS) at `stored`."""
    with Image.open(photo) as handle:
        ImageOps.exif_transpose(handle).convert("RGB").save(stored, "JPEG", quality=95)


def check_extra(out, photos):
    """Validate an --extra-photos run before anything is loaded or written; returns the loaded (data, predictions)."""
    out = Path(out)
    try:
        data = json.loads((out / "data.json").read_text())
        predictions = json.loads((out / "predictions.json").read_text())
    except FileNotFoundError as error:
        raise SystemExit(
            f"{error.filename} not found: run a normal `just outfit-build` first, then add photos"
        ) from error
    ids = [Path(p).parent.name for p in photos]
    for snap in sorted({i for i in ids if ids.count(i) > 1}):
        raise SystemExit(
            f"two extra photos share the folder name {snap!r}: the folder name is the snap id, so rename one"
        )
    existing = {s["snap"] for s in data["snaps"]}
    for snap in ids:
        if snap in existing:
            raise SystemExit(
                f"snap {snap!r} already exists in {out / 'data.json'}: pick a different folder name for the photo"
            )
    return data, predictions


def build_extra(
    photos,
    segmenter,
    person_model,
    out,
    person_conf=0.3,
    seg_conf=0.25,
    proximity=True,
    strategy="whole",
):
    """Append `photos` (snap id = parent folder name) to the existing build in `out`; returns the new snap ids.

    Existing snaps, photos, masks and assignments.json are untouched. The stored copy is upright (EXIF orientation applied)
    and re-encoded as JPEG without metadata (no GPS); the detectors run on it.
    """
    out = Path(out)
    data, predictions = check_extra(out, photos)
    added = []
    for photo in photos:
        snap = Path(photo).parent.name
        stored = out / "photos" / f"{snap}.jpg"
        store_upright(photo, stored)
        entry, found = process_photo(
            snap,
            stored,
            segmenter,
            person_model,
            out,
            person_conf,
            seg_conf,
            proximity,
            strategy,
        )
        data["snaps"].append(entry)
        predictions.update(found)
        added.append(snap)
    _write_json_atomic(out / "data.json", data)
    _write_json_atomic(out / "predictions.json", predictions)
    return added
