"""Build the data for hand-labelling which garment classes each detected person wears (the presence set).

The images are chosen by a rule fixed before any labelling. Batch 1 (the default): the top N_SNAPS snaps by disagreement `score` in the
strategy benchmark's disagreement.json (highest first), ties broken by snap id ascending, comparing the ids as text (the
folder name, so "10" comes before "9"). Batch 2 (--select remaining --exclude-from <batch 1 folder>): all snaps not yet built, by snap id
ascending as text, so the batches together are the whole population. Under the output folder: photos/<id>.jpg (upright, no metadata),
masks/<id>-person<n>.png (white person masks), data.json (what the labelling page reads) and predictions.json
(the class set each strategy assigned to each person, never served). data.json is blind: no score, no strategy name, no
class a pipeline found, and the snaps are listed by id, not by score, so nothing says why a photo was chosen.
Batch 3 (--select random-singles --n N --seed S): N snaps drawn uniformly at random without replacement, with
random.Random(S), from the snaps tagged `single` in people.jsonl, their ids sorted as text first (so the draw does not
depend on the file order); their class sets come from the benchmark per-photo cache. predictions.json also records each
snap's `subset` (single|multi) so the scorer can stratify; data.json never carries it.
"""

import json
import random
import shutil
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark
import outfit_build
from coolhunter_core.people import person_masks

N_SNAPS = 11
CLASSES = (
    "bag",
    "belt",
    "footwear",
    "outer",
    "dress",
    "sunglasses",
    "pants",
    "top",
    "shorts",
    "skirt",
    "headwear",
    "scarf/tie",
)


def select_snaps(disagreement, n=None, select="top", exclude=()):
    """Ids of the snaps to build, skipping those in `exclude`. select "top" (default): the n (default N_SNAPS) with the
    highest `score`, highest first, equal scores by id as text, ascending. select "remaining": every snap not excluded,
    ordered by id ascending as text ("10" before "9"), never by score; n, when given, caps the count."""
    snaps = {
        snap: info
        for snap, info in disagreement["snaps"].items()
        if snap not in set(exclude)
    }
    if select == "remaining":
        return sorted(snaps)[:n]
    if select != "top":
        raise ValueError(f"unknown selection {select!r}: use 'top' or 'remaining'")
    ranked = sorted(snaps.items(), key=lambda kv: (-kv[1]["score"], kv[0]))
    return [snap for snap, _ in ranked[: N_SNAPS if n is None else n]]


def select_random_singles(subsets, n, seed, exclude=()):
    """Ids (sorted as text) of `n` snaps drawn at random, without replacement, from those tagged "single" in `subsets`
    ({snap id as text: subset}) and not in `exclude`: random.Random(seed).sample over the candidate ids sorted as text."""
    if n is None or seed is None:
        raise SystemExit("--select random-singles needs both --n and --seed")
    taken = set(exclude)
    candidates = sorted(
        snap
        for snap, subset in subsets.items()
        if subset == "single" and snap not in taken
    )
    if n > len(candidates):
        raise SystemExit(
            f"--n {n} is more than the {len(candidates)} single-person snaps left to draw from"
        )
    return sorted(random.Random(seed).sample(candidates, n))


def strategy_sets(cache_dir, snaps):
    """A disagreement.json-shaped dict for `snaps`, from the benchmark per-photo cache (<snap>.whole.json and
    <snap>.person_first.json): per snap and person the sorted classes each strategy assigned. SystemExit names a
    missing cache file (no model is run)."""
    out = {}
    for snap in snaps:
        records = {}
        for strategy in ("whole", "person_first"):
            path = Path(cache_dir) / f"{snap}.{strategy}.json"
            if not path.is_file():
                raise SystemExit(
                    f"{path} not found: snap {snap} has no cached {strategy} result, run `just strategy-bench` first"
                )
            records[strategy] = benchmark.class_sets(json.loads(path.read_text()))
        if len(records["whole"]) != len(records["person_first"]):
            raise SystemExit(f"snap {snap}: the cached strategies saw different people")
        people = [
            {
                "person": n,
                "whole": a,
                "person_first": b,
                "difference": len(set(a) ^ set(b)),
            }
            for n, (a, b) in enumerate(
                zip(records["whole"], records["person_first"], strict=True)
            )
        ]
        out[snap] = {"people": people, "score": sum(p["difference"] for p in people)}
    return {"snaps": out}


def subsets_for(snaps, people, extra_ids=()):
    """{snap: "single"|"multi"}: from `people` ({id: subset}); extra photos and snaps people.jsonl does not list count as multi."""
    return {
        snap: "multi" if snap in set(extra_ids) else people.get(snap, "multi")
        for snap in snaps
    }


def excluded_snaps(folders):
    """The snap ids already listed in the data.json of each presence folder."""
    found = set()
    for folder in folders:
        path = Path(folder) / "data.json"
        if not path.is_file():
            raise SystemExit(
                f"{path} not found: --exclude-from needs a folder presence-build already filled"
            )
        found.update(snap["snap"] for snap in json.loads(path.read_text())["snaps"])
    return found


def find_photos(snaps, photos_dir, extra_photos=()):
    """{snap: photo path}: an --extra-photos path whose parent folder is the id, else photos_dir/<id>/main.jpg."""
    extras = {Path(p).parent.name: Path(p) for p in extra_photos}
    found = {
        snap: extras.get(snap) or Path(photos_dir) / snap / "main.jpg" for snap in snaps
    }
    missing = sorted(snap for snap, path in found.items() if not path.is_file())
    if missing:
        raise SystemExit(
            f"photos not found for snaps: {', '.join(missing)} (pass extra photos with --extra-photos)"
        )
    return found


def refuse_if_labelled(out, force=False):
    """Stop when `out` already holds labels.json: a rebuild may pick other people, so the labels would not match."""
    if (Path(out) / "labels.json").exists() and not force:
        raise SystemExit(
            f"{Path(out) / 'labels.json'} already exists: move it away first, or pass --force to build anyway"
        )


def build(
    disagreement, photos, person_model, out, person_conf=0.3, force=False, subsets=None
):
    """Write photos/, masks/, data.json and predictions.json under `out` for the snaps of `photos` ({id: path}) and return
    the ids (listed by id as text). `subsets` ({snap: "single"|"multi"}), when given, is recorded per snap in predictions.json
    only. Refuses (SystemExit) when `out` holds labels.json, unless `force`."""
    out = Path(out)
    refuse_if_labelled(out, force)
    for folder in ("photos", "masks"):
        shutil.rmtree(out / folder, ignore_errors=True)
        (out / folder).mkdir(parents=True)
    snaps, predictions = [], {}
    for snap in sorted(photos):
        stored = out / "photos" / f"{snap}.jpg"
        outfit_build.store_upright(photos[snap], stored)
        with Image.open(stored) as handle:
            width, height = handle.size
        listed = []
        for n, person in enumerate(person_masks(person_model, stored, person_conf)):
            outfit_build._write_mask(
                person["mask"],
                out / "masks" / f"{snap}-person{n}.png",
                outfit_build.PERSON,
            )
            listed.append(
                {
                    "index": n,
                    "box": [float(v) for v in person["box"]],
                    "mask": f"masks/{snap}-person{n}.png",
                }
            )
        snaps.append(
            {
                "snap": snap,
                "photo": f"photos/{snap}.jpg",
                "width": width,
                "height": height,
                "people": listed,
            }
        )
        found = {p["person"]: p for p in disagreement["snaps"][snap]["people"]}
        predictions[snap] = {
            strategy: {
                str(n): found.get(n, {}).get(strategy, []) for n in range(len(listed))
            }
            for strategy in ("whole", "person_first")
        }
        if subsets is not None:
            predictions[snap]["subset"] = subsets[snap]
    (out / "data.json").write_text(
        json.dumps({"classes": list(CLASSES), "snaps": snaps}, indent=2)
    )
    (out / "predictions.json").write_text(json.dumps(predictions, indent=2))
    return [s["snap"] for s in snaps]
