"""Build the data for hand-labelling which person wears each garment, plus the predictions to score against.

For every chosen snap: the photo, one RGBA overlay mask per segmenter instance (every instance, duplicates too),
data.json (what the labelling page reads: people boxes and garments, never a prediction) and predictions.json
({garment_id: {"person", "status", "share"}} from `associate` and `dedupe`, kept apart and never served). No retrieval:
only the segmenter, the person detector and the association rule run.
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
from people import detect
from queries import segmenter_queries

OVERLAY = (255, 215, 0, 150)  # RGBA of a garment overlay; everything outside the mask is transparent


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


def _write_mask(mask, path):
    pixels = np.zeros((*mask.shape, 4), dtype=np.uint8)
    pixels[mask] = OVERLAY
    Image.fromarray(pixels, "RGBA").save(path)


def build(photos, segmenter, person_model, out, person_conf=0.3, seg_conf=0.25):
    """Write photos/, masks/, data.json and predictions.json under `out` (previous ones are replaced); returns the snap count."""
    out = Path(out)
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
        boxes, _ = detect(person_model, photo, person_conf)
        people = [{"box": b["xyxy"], "conf": b["conf"]} for b in boxes]
        inputs = [{"class": q["our_class"], "mask": q["mask"], "score": q["score"]} for q in queries]
        results = associate.dedupe(inputs, associate.associate(inputs, people))
        garments = []
        for n, (query, result) in enumerate(zip(queries, results, strict=True)):
            garment_id = f"{snap}-{n}"
            _write_mask(query["mask"], out / "masks" / f"{garment_id}.png")
            garments.append({"garment_id": garment_id, "class": query["our_class"], "mask": f"masks/{garment_id}.png",
                             "box": _box(query["mask"])})
            predictions[garment_id] = {"person": result["person"], "status": result["status"], "share": result["share"]}
        snaps.append({"snap": snap, "photo": f"photos/{snap}.jpg", "width": width, "height": height,
                      "people": [{"index": n, "box": [float(v) for v in p["box"]]} for n, p in enumerate(people)],
                      "garments": garments})
    (out / "data.json").write_text(json.dumps({"snaps": snaps}, indent=2))
    (out / "predictions.json").write_text(json.dumps(predictions, indent=2))
    return len(snaps)
