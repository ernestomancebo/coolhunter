"""Benchmark of the two outfit segmentation strategies, "whole" (A) and "person_first" (B), see person_first.py.

(a) Single-person recall: over the OCEANS snaps tagged `single` that have labels, per street class: labelled items,
detected (the class is among the garments assigned to the main person, the tallest-box person), recall, and "unlisted"
(garments of a street class the snap does not list assigned to the main person; a paired class counts once; a rough
false-positive proxy), plus the median seconds per photo of each strategy. Labelled items follow street_set (items not
flagged ambiguous, plus `glasses` counted as sunglasses; the 8 street classes) and street_set.segmenter_check does the
labelled/detected counting.

(b) Multi-person agreement: over the snaps tagged `multi` plus extra photos (snap id = parent folder name): per snap and
person the sorted class sets each strategy assigned and a disagreement score (size of the symmetric difference, summed
over people). There are no labels for this part: it measures how often the strategies differ, not which one is right.

The reading of (a) is fixed in docs/superpowers/plans/2026-12-03-person-first.md before any run: B is better for a class
when its recall exceeds A's by at least MIN_GAIN and its unlisted count does not rise by more than MAX_UNLISTED_RISE;
otherwise "no clear difference"; classes with fewer than SMALL_SAMPLE labelled items are marked small-sample.

Per-photo results are cached as JSON in the cache folder (gitignored); a cached result is reused only when the
parameters, the photo's size and the segmentation constants are unchanged. Seconds time the segmentation and
association of a strategy; the person detection, shared by both, is recorded apart as people_seconds. Within a photo the
strategies run in the order whole, person_first, so a warm-up cost falls on the first photo's whole run only.
"""

import json
import os
import statistics
import sys
import time
from pathlib import Path

# torch is imported before faiss (street_set pulls faiss in): see run.py
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
import torch  # noqa: F401

_EXPERIMENTS = Path(__file__).resolve().parents[1]
sys.path[:0] = [
    str(_EXPERIMENTS / "embedder_eval"),
    str(_EXPERIMENTS / "oceans_snaps"),
    str(Path(__file__).resolve().parent),
]
import associate
import person_first
import street_set
from person_masks import person_masks

STRATEGIES = person_first.STRATEGIES
STREET_CLASSES = street_set.STREET_CLASSES
MIN_GAIN = 0.05  # B's recall must exceed A's by at least this (5 points)
MAX_UNLISTED_RISE = (
    0.10  # and its unlisted count must not rise by more than this fraction
)
SMALL_SAMPLE = 20  # classes with fewer labelled items are marked small-sample
TOP = 15  # snaps shown in the disagreement table
VERDICT_LABELS = ("B better", "no clear difference")
_EPS = 1e-9


def main_person(people):
    """Index of the tallest-box person (the lowest index on a tie), None without people. `people` are record people."""
    if not people:
        return None
    return max(people, key=lambda p: (p["box"][3] - p["box"][1], -p["index"]))["index"]


def class_sets(record):
    """[sorted classes of the garments assigned to person i], one list per person of the record (duplicates and
    unknowns are not assigned)."""
    sets = [set() for _ in record["people"]]
    for g in record["garments"]:
        if g["status"] == "assigned" and g["person"] is not None:
            sets[g["person"]].add(g["class"])
    return [sorted(s) for s in sets]


def _main_garments(record):
    """The assigned garments of the main person, a paired class counted once."""
    main = main_person(record["people"])
    if main is None:
        return []
    out, paired = [], set()
    for g in record["garments"]:
        if g["status"] != "assigned" or g["person"] != main:
            continue
        if g["class"] in associate.PAIRED:
            if g["class"] in paired:
                continue
            paired.add(g["class"])
        out.append(g)
    return out


def single_recall(snaps, people, results):
    """{class: {labelled, detected, recall, unlisted}} of one strategy over the single-person snaps in `snaps`.

    `people` is {snap id as text: subset}; `results` is {snap id as text: record} (a KeyError for a missing one).
    """
    detections, unlisted = {}, dict.fromkeys(STREET_CLASSES, 0)
    for snap in street_set._single_snaps(snaps, people):
        garments = _main_garments(results[str(snap["id"])])
        detections[snap["id"]] = sorted({g["class"] for g in garments})
        listed, _ = street_set._classes(snap)
        for g in garments:
            if g["class"] in unlisted and g["class"] not in listed:
                unlisted[g["class"]] += 1
    checked = street_set.segmenter_check(snaps, people, detections)
    out = {}
    for name in STREET_CLASSES:
        labelled = sum(checked[s][name]["labelled"] for s in checked)
        detected = sum(checked[s][name]["found"] for s in checked)
        out[name] = {
            "labelled": labelled,
            "detected": detected,
            "recall": detected / labelled if labelled else None,
            "unlisted": unlisted[name],
        }
    return out


def verdict(a, b):
    """The pre-registered reading for one class from A's and B's cells: {"verdict", "recall_gain", "unlisted_change",
    "small_sample"}. B is better when recall_B - recall_A >= MIN_GAIN and unlisted_B <= unlisted_A * (1 + MAX_UNLISTED_RISE)."""
    small = a["labelled"] < SMALL_SAMPLE
    if a["recall"] is None or b["recall"] is None:
        return {
            "verdict": "no clear difference",
            "recall_gain": None,
            "unlisted_change": None,
            "small_sample": small,
        }
    gain = b["recall"] - a["recall"]
    better = (
        gain >= MIN_GAIN - _EPS
        and b["unlisted"] <= a["unlisted"] * (1 + MAX_UNLISTED_RISE) + _EPS
    )
    change = (b["unlisted"] - a["unlisted"]) / a["unlisted"] if a["unlisted"] else None
    return {
        "verdict": VERDICT_LABELS[0] if better else VERDICT_LABELS[1],
        "recall_gain": gain,
        "unlisted_change": change,
        "small_sample": small,
    }


def median_seconds(results):
    """Median of the strategy seconds of the records in {snap: record}; None without records."""
    return (
        statistics.median(r["seconds"] for r in results.values()) if results else None
    )


def disagreement(a, b):
    """Compare two {snap: record} sets (A and B over the same photos): per snap and person the class sets, the score
    (symmetric difference summed over people), and the class-level counts only one strategy assigned."""
    snaps, whole_only, first_only = {}, 0, 0
    for snap in sorted(a):
        if len(a[snap]["people"]) != len(b[snap]["people"]):
            raise ValueError(f"snap {snap}: the strategies saw different people")
        people = []
        for n, (sa, sb) in enumerate(
            zip(class_sets(a[snap]), class_sets(b[snap]), strict=True)
        ):
            people.append(
                {
                    "person": n,
                    "whole": sa,
                    "person_first": sb,
                    "difference": len(set(sa) ^ set(sb)),
                }
            )
            whole_only += len(set(sa) - set(sb))
            first_only += len(set(sb) - set(sa))
        snaps[snap] = {
            "people": people,
            "score": sum(p["difference"] for p in people),
            "unassigned": {
                "whole": sum(g["status"] != "assigned" for g in a[snap]["garments"]),
                "person_first": sum(
                    g["status"] != "assigned" for g in b[snap]["garments"]
                ),
            },
        }
    return {
        "snaps": snaps,
        "whole_only": whole_only,
        "person_first_only": first_only,
        "total": sum(s["score"] for s in snaps.values()),
    }


def top_snaps(result, n=TOP):
    """[{"snap", "score"}] of the n most disagreeing snaps, highest score first, ties by id as text."""
    ranked = sorted(result["snaps"].items(), key=lambda kv: (-kv[1]["score"], kv[0]))
    return [{"snap": snap, "score": value["score"]} for snap, value in ranked[:n]]


def _params(photo, person_conf, seg_conf, proximity, model_key):
    return {
        "person_conf": person_conf,
        "seg_conf": seg_conf,
        "proximity": proximity,
        "models": model_key,
        "photo_bytes": Path(photo).stat().st_size,
        "pad": person_first.PERSON_PAD,
        "min_side": person_first.MIN_PERSON_SIDE,
        "max_people": person_first.MAX_PEOPLE,
    }


def photo_results(snap, photo, get_models, cache_dir, params, clock=time.perf_counter):
    """{strategy: record} for one photo, from the cache when valid, else computed (one person detection shared by the
    strategies that miss) and cached. `get_models()` -> (segmenter, person model) is called only on a miss."""
    cache_dir = Path(cache_dir)
    found, missing = {}, []
    for strategy in STRATEGIES:
        path = cache_dir / f"{snap}.{strategy}.json"
        record = json.loads(path.read_text()) if path.is_file() else None
        if record is not None and record["params"] == json.loads(json.dumps(params)):
            found[strategy] = record
        else:
            missing.append(strategy)
    if missing:
        segmenter, person_model = get_models()
        start = clock()
        people = person_masks(person_model, photo, params["person_conf"])
        people_seconds = clock() - start
        cache_dir.mkdir(parents=True, exist_ok=True)
        for strategy in missing:
            start = clock()
            entries, notes = person_first.segment_photo(
                strategy,
                segmenter,
                photo,
                people,
                params["seg_conf"],
                params["proximity"],
            )
            seconds = clock() - start
            record = {
                "snap": str(snap),
                "strategy": strategy,
                "params": params,
                "seconds": seconds,
                "people_seconds": people_seconds,
                "notes": notes,
                "people": [
                    {"index": n, "box": [float(v) for v in p["box"]]}
                    for n, p in enumerate(people)
                ],
                "garments": [
                    {
                        "id": e["id"],
                        "class": e["class"],
                        "person": e["person"],
                        "status": e["status"],
                        "score": e["score"],
                    }
                    for e in entries
                ],
            }
            (cache_dir / f"{snap}.{strategy}.json").write_text(json.dumps(record))
            found[strategy] = record
    return found


def _read_jsonl(path):
    path = Path(path)
    if not path.is_file():
        raise SystemExit(f"{path} not found")
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _photo(photos_dir, snap):
    return Path(photos_dir) / str(snap) / "main.jpg"


def run_benchmark(
    photos_dir,
    snaps_path,
    people_path,
    extra_photos,
    cache_dir,
    out,
    get_models,
    person_conf=0.3,
    seg_conf=0.25,
    proximity=True,
    model_key="",
):
    """Run (or read from the cache) both strategies on the labelled single snaps, the multi snaps and the extra photos;
    write `out` (markdown), its .json and cache_dir/disagreement.json; returns the report dict."""
    snaps = _read_jsonl(snaps_path)
    subsets = {str(t["id"]): t["subset"] for t in _read_jsonl(people_path)}
    singles = [s for s in snaps if subsets.get(str(s["id"])) == "single"]
    multis = sorted(
        (i for i, subset in subsets.items() if subset == "multi"),
        key=lambda i: (len(i), i),
    )
    extras = {Path(p).parent.name: Path(p) for p in extra_photos}
    if len(extras) != len(list(extra_photos)):
        raise SystemExit(
            "two extra photos share a parent folder name: the folder name is the snap id"
        )
    clash = sorted(set(extras) & set(multis))
    if clash:
        raise SystemExit(f"extra photo ids already are multi snaps: {', '.join(clash)}")
    photos = {str(s["id"]): _photo(photos_dir, s["id"]) for s in singles}
    multi_photos = {i: _photo(photos_dir, i) for i in multis} | extras
    missing = sorted(i for i, p in (photos | multi_photos).items() if not p.is_file())
    if missing:
        raise SystemExit(f"photos not found for snaps: {', '.join(missing)}")

    def evaluate(batch):
        return {
            i: photo_results(
                i,
                p,
                get_models,
                cache_dir,
                _params(p, person_conf, seg_conf, proximity, model_key),
            )
            for i, p in batch.items()
        }

    single = evaluate(photos)
    multi = evaluate(multi_photos)
    by_strategy = {st: {i: r[st] for i, r in single.items()} for st in STRATEGIES}
    cells = {st: single_recall(snaps, subsets, by_strategy[st]) for st in STRATEGIES}
    multi_by = {st: {i: r[st] for i, r in multi.items()} for st in STRATEGIES}
    compared = disagreement(multi_by["whole"], multi_by["person_first"])
    cache_dir = Path(cache_dir)
    (cache_dir / "disagreement.json").write_text(json.dumps(compared, indent=2))
    report = {
        "params": {
            "person_conf": person_conf,
            "seg_conf": seg_conf,
            "proximity": proximity,
            "pad": person_first.PERSON_PAD,
            "min_side": person_first.MIN_PERSON_SIDE,
            "max_people": person_first.MAX_PEOPLE,
            "min_gain": MIN_GAIN,
            "max_unlisted_rise": MAX_UNLISTED_RISE,
            "small_sample": SMALL_SAMPLE,
        },
        "single": {
            "snaps": len(photos),
            "strategies": {
                st: {
                    "median_seconds": median_seconds(by_strategy[st]),
                    "classes": cells[st],
                }
                for st in STRATEGIES
            },
            "verdicts": {
                c: verdict(cells["whole"][c], cells["person_first"][c])
                for c in STREET_CLASSES
            },
        },
        "multi": {
            "snaps": len(multi_photos),
            "extra_photos": len(extras),
            "whole_only": compared["whole_only"],
            "person_first_only": compared["person_first_only"],
            "total_disagreement": compared["total"],
            "median_seconds": {st: median_seconds(multi_by[st]) for st in STRATEGIES},
            "top": top_snaps(compared),
        },
    }
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(format_report(report))
    out.with_suffix(".json").write_text(json.dumps(report, indent=2))
    return report


def _num(value, digits=3):
    return "-" if value is None else f"{value:.{digits}f}"


def format_report(report):
    """Markdown of the report: numbers only (the verdict column is the pre-registered rule applied mechanically)."""
    single, multi, p = report["single"], report["multi"], report["params"]
    a, b = single["strategies"]["whole"], single["strategies"]["person_first"]
    lines = [
        "# Strategy benchmark: whole (A) against person_first (B)",
        "",
        (
            f"Parameters: person_conf {p['person_conf']}, seg_conf {p['seg_conf']}, proximity {p['proximity']}, pad {p['pad']}, "
            f"min side {p['min_side']}, max people {p['max_people']}. Rule (docs/superpowers/plans/2026-12-03-person-first.md): "
            f"B better when recall gain >= {p['min_gain']} and unlisted rise <= {p['max_unlisted_rise']}; "
            f"small sample under {p['small_sample']} labelled."
        ),
        "",
        f"## Single-person recall ({single['snaps']} snaps)",
        "",
        "| class | labelled | A detected | A recall | A unlisted | B detected | B recall | B unlisted | recall gain | verdict |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name in STREET_CLASSES:
        ca, cb, v = a["classes"][name], b["classes"][name], single["verdicts"][name]
        mark = " (small sample)" if v["small_sample"] else ""
        lines.append(
            f"| {name} | {ca['labelled']} | {ca['detected']} | {_num(ca['recall'])} | {ca['unlisted']} | "
            f"{cb['detected']} | {_num(cb['recall'])} | {cb['unlisted']} | {_num(v['recall_gain'])} | "
            f"{v['verdict']}{mark} |"
        )
    lines += [
        "",
        f"Median seconds per photo: A {_num(a['median_seconds'])}, B {_num(b['median_seconds'])}.",
        "",
        f"## Multi-person agreement ({multi['snaps']} snaps, {multi['extra_photos']} extra photos)",
        "",
        (
            f"Garment classes assigned by A and not B: {multi['whole_only']}; by B and not A: {multi['person_first_only']}; "
            f"total disagreement {multi['total_disagreement']}. Median seconds per photo: "
            f"A {_num(multi['median_seconds']['whole'])}, B {_num(multi['median_seconds']['person_first'])}. "
            "No labels: this is not an accuracy."
        ),
        "",
        f"| snap | disagreement (top {TOP}) |",
        "| --- | --- |",
    ]
    lines += [f"| {t['snap']} | {t['score']} |" for t in multi["top"]]
    return "\n".join(lines) + "\n"


def model_loader(segmenter_path, person_weights):
    """A memoised `get_models()` loading the segmenter and the person model (ultralytics) on first use."""
    cached = []

    def get_models():
        if not cached:
            if not Path(segmenter_path).is_file():
                raise SystemExit(
                    f"--segmenter: file not found: {segmenter_path} (needed: some photo is not cached)"
                )
            from ultralytics import YOLO

            cached.append((YOLO(str(segmenter_path)), YOLO(str(person_weights))))
        return cached[0]

    return get_models
