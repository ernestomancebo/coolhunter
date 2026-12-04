"""The street test set: a fixed dev/test split, fine-type relevance, query building and the segmenter street check.

Street queries are garments cut from OCEANS snaps that show one prominent person. Only our 8 street classes exist
there (there is no dress, skirt, shorts or scarf/tie item in the snaps), and the snap's labels decide which classes a
query may take. The photos are licence restricted: everything written here stays under ml/datasets/.
"""

import hashlib
import json
import os
import random
from pathlib import Path

from coolhunter_core import fusion
from coolhunter_core.catalog import ARTICLE_TYPE_TO_CLASS
from coolhunter_core.index import rows_by_class, search
from coolhunter_core.segmentation import best_per_slot, crop, segmenter_queries
from PIL import Image

STREET_CLASSES = (
    "footwear",
    "pants",
    "top",
    "outer",
    "headwear",
    "sunglasses",
    "bag",
    "belt",
)
DEV_SNAPS = 25

# English label (labels.py) -> Myntra article types that count as the same kind of garment. Only labels with a
# confident catalog type are listed: coat, cardigan and fleece have none, and the generic labels (shoes, pants, hat,
# bag, belt, glasses) would only restate the class filter.
FINE_TYPES = {
    "jeans": ["Jeans"],
    "t-shirt": ["Tshirts"],
    "cut-and-sew top": ["Tshirts", "Tops"],
    "shirt": ["Shirts"],
    "sweatshirt": ["Sweatshirts"],
    "hoodie": ["Sweatshirts"],  # Myntra files hoodies under Sweatshirts
    "knit sweater": ["Sweaters"],
    "jacket": ["Jackets"],
    "denim jacket": ["Jackets"],  # the catalog has no denim jacket type
    "down jacket": ["Jackets"],
    "vest": ["Waistcoat"],
    "down vest": ["Waistcoat"],
}
for _label, _types in FINE_TYPES.items():
    _missing = [t for t in _types if t not in ARTICLE_TYPE_TO_CLASS]
    if _missing:
        raise RuntimeError(
            f"fine types of {_label!r} are not in the catalog map: {_missing}"
        )


def fine_types(label):
    """The article types of an English label, or None when the label is generic or has no confident type."""
    types = FINE_TYPES.get(label)
    return list(types) if types else None


def split(snap_ids):
    """{id: "dev" | "test"}: ids ordered by sha1(str(id)), the first 25 dev and the rest test. Pure, no seed."""
    ordered = sorted(
        snap_ids, key=lambda snap_id: hashlib.sha1(str(snap_id).encode()).hexdigest()
    )
    return {
        snap_id: "dev" if rank < DEV_SNAPS else "test"
        for rank, snap_id in enumerate(ordered)
    }


# Labels flagged ambiguous in the label table that the street test accepts anyway (decided by the owner):
# OCEANS "glasses" may be clear lenses, but they are counted as sunglasses here.
ACCEPTED_AMBIGUOUS = frozenset({"glasses"})


def _certain(item):
    return not item.get("ambiguous") or item.get("english") in ACCEPTED_AMBIGUOUS


def _single_snaps(snaps, people):
    """The snaps whose main photo shows one prominent person; a snap absent from people is an error."""
    missing = [str(s["id"]) for s in snaps if str(s["id"]) not in people]
    if missing:
        raise ValueError(
            f"snaps missing from people.jsonl (re-run `just oceans-people`): {', '.join(missing)}"
        )
    return [s for s in snaps if people[str(s["id"])] == "single"]


def _classes(snap):
    """(listed classes, non-ambiguous classes) among the street classes of a snap's mapped items."""
    listed = {
        i["our_class"] for i in snap["items"] if i.get("our_class") in STREET_CLASSES
    }
    sure = {
        i["our_class"]
        for i in snap["items"]
        if i.get("our_class") in STREET_CLASSES and _certain(i)
    }
    return listed, sure


def build_queries(
    snaps,
    people,
    segmenter,
    load_image,
    crop_style,
    out_dir,
    photos_dir=Path("ml/datasets/oceans-snaps/images"),
):
    """(queries, stats) from the single-person snaps; writes the crop JPEGs under out_dir/crops.

    `snaps` are snaps-mapped.jsonl records, `people` is {snap id as text: subset}. The photo of a snap is
    photos_dir/<id>/main.jpg, read through load_image(path). stats: skipped_crops (rejected by queries.crop),
    snaps, and detected ({snap id: [classes the segmenter found]}, input of segmenter_check).
    """
    out_dir = Path(out_dir)
    singles = _single_snaps(snaps, people)
    splits = split([s["id"] for s in singles])
    (out_dir / "crops").mkdir(parents=True, exist_ok=True)
    queries, detected, skipped = [], {}, 0
    for snap in singles:
        photo = Path(photos_dir) / str(snap["id"]) / "main.jpg"
        found = segmenter_queries(segmenter, [photo])
        detected[snap["id"]] = sorted({q["our_class"] for q in found})
        _, sure = _classes(snap)
        wanted = [q for q in best_per_slot(found) if q["our_class"] in sure]
        if not wanted:
            continue
        image = load_image(photo)
        for query in sorted(wanted, key=lambda q: q["our_class"]):
            piece = crop(image, query["mask"], crop_style)
            if piece is None:
                skipped += 1
                continue
            garment_id = f"{snap['id']}-{query['our_class']}"
            piece.save(out_dir / "crops" / f"{garment_id}.jpg", quality=92)
            label = next(
                i["english"]
                for i in snap["items"]
                if i.get("our_class") == query["our_class"] and _certain(i)
            )
            queries.append(
                {
                    "garment_id": garment_id,
                    "snap": snap["id"],
                    "split": splits[snap["id"]],
                    "our_class": query["our_class"],
                    "label_english": label,
                    "fine_types": fine_types(label),
                    "crop": f"crops/{garment_id}.jpg",
                    "score": query["score"],
                }
            )
    return queries, {
        "skipped_crops": skipped,
        "snaps": len(singles),
        "detected": detected,
    }


def segmenter_check(snaps, people, detections_by_snap):
    """{split: {class: {labelled, found, recall, unlisted_detections}}} over the single-person snaps.

    labelled: snaps that list the class with a non-ambiguous item; found: those where the segmenter detected it;
    recall: found / labelled (None without labelled snaps); unlisted_detections: snaps where the class was detected
    but the snap does not list it (a rough false-positive count; an unlisted garment can still be worn).
    """
    singles = _single_snaps(snaps, people)
    splits = split([s["id"] for s in singles])
    out = {
        name: {
            c: {"labelled": 0, "found": 0, "unlisted_detections": 0}
            for c in STREET_CLASSES
        }
        for name in ("dev", "test")
    }
    for snap in singles:
        listed, sure = _classes(snap)
        detected = set(detections_by_snap[snap["id"]])
        cells = out[splits[snap["id"]]]
        for name in STREET_CLASSES:
            if name in sure:
                cells[name]["labelled"] += 1
                cells[name]["found"] += name in detected
            if name in detected and name not in listed:
                cells[name]["unlisted_detections"] += 1
    for cells in out.values():
        for cell in cells.values():
            cell["recall"] = (
                cell["found"] / cell["labelled"] if cell["labelled"] else None
            )
    return out


def sample_garments(queries, n=40, seed=0, exclude=frozenset()):
    """About n test-split garments, stratified by class: at least 2 per class when it has them, never more than it has.

    The remaining places go to the classes with the lowest sampled share, so the sample follows the class sizes.
    Garment ids in `exclude` are never drawn (a class with fewer left than its quota gives what it has).
    Deterministic for a given seed; the result is ordered by garment id.
    """
    by_class = {}
    for query in sorted(
        (q for q in queries if q["split"] == "test" and q["garment_id"] not in exclude),
        key=lambda q: q["garment_id"],
    ):
        by_class.setdefault(query["our_class"], []).append(query)
    rng = random.Random(seed)
    for name in sorted(by_class):
        rng.shuffle(by_class[name])
    quota = {name: min(2, len(found)) for name, found in by_class.items()}
    while sum(quota.values()) < n:
        open_classes = [name for name in by_class if quota[name] < len(by_class[name])]
        if not open_classes:
            break
        quota[
            min(
                open_classes, key=lambda name: (quota[name] / len(by_class[name]), name)
            )
        ] += 1
    chosen = [q for name, found in by_class.items() for q in found[: quota[name]]]
    return sorted(chosen, key=lambda q: q["garment_id"])


META = "_meta"  # key.json entry that is not a candidate: {"seeds": [...], "pooled": {garment_id: [embedder names]}}


def _write_json_atomic(path, data):
    """Write JSON through a temp file in the same directory and rename it over `path` (a server may be reading it)."""
    path = Path(path)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, indent=2))
    os.replace(temp, path)


def _search_hits(sample, embedders, indexes, rows, crop_loader, top):
    """{garment id: {row position: {embedder: rank}}}: each embedder's class-filtered top results per garment."""
    by_class = rows_by_class([row["our_class"] for row in rows])
    found = {}
    for query in sample:
        vectors = {
            name: embedder.embed([crop_loader(query)])
            for name, embedder in embedders.items()
        }
        hits = {}
        for name in embedders:
            positions, _ = search(
                indexes[name],
                vectors[name],
                top,
                subset=by_class.get(query["our_class"], []),
            )
            for rank, position in enumerate(
                (int(p) for p in positions[0] if p >= 0), 1
            ):
                hits.setdefault(position, {})[name] = rank
        found[query["garment_id"]] = hits
    return found


def _assemble(sample, found, embedders, rows, out_dir, seed, pool, key):
    """Add the sampled garments to `pool` and `key` (both mutated; empty for a fresh build) and write the images.

    A catalog row that already has a cid in `key` keeps it; the others are numbered after the current maximum, in
    shuffled order. Candidates of each garment are shuffled. Files are not written here, except the new images.
    """
    rng = random.Random(seed)
    cid_of = {entry["row_id"]: cid for cid, entry in key.items() if cid != META}
    position_cid = {
        p: cid_of[rows[p]["id"]]
        for hits in found.values()
        for p in hits
        if rows[p]["id"] in cid_of
    }
    used = sorted({p for hits in found.values() for p in hits} - set(position_cid))
    rng.shuffle(used)
    start = max((int(cid[1:]) for cid in key if cid != META), default=0)
    for number, position in enumerate(used, start + 1):
        position_cid[position] = f"c{number:04d}"
    (out_dir / "candidates").mkdir(parents=True, exist_ok=True)
    for position in used:
        cid = position_cid[position]
        with Image.open(rows[position]["path"]) as image:
            image.convert("RGB").save(out_dir / "candidates" / f"{cid}.jpg", quality=92)
        key[cid] = {"row_id": rows[position]["id"], "hits": {}}
    meta = key.setdefault(META, {"seeds": [], "pooled": {}})
    meta["seeds"].append(seed)
    for query in sample:
        hits = found[query["garment_id"]]
        order = sorted(hits)
        rng.shuffle(order)
        for position in order:
            key[position_cid[position]]["hits"][query["garment_id"]] = hits[position]
        meta["pooled"][query["garment_id"]] = sorted(embedders)
        pool["garments"].append(
            {
                "garment_id": query["garment_id"],
                "our_class": query["our_class"],
                "crop": query["crop"],
                "candidates": [
                    {
                        "cid": position_cid[p],
                        "image": f"candidates/{position_cid[p]}.jpg",
                    }
                    for p in order
                ],
            }
        )


def build_pool(sample, embedders, indexes, rows, crop_loader, out_dir, top=5, seed=0):
    """Pool each embedder's top results per sampled garment for blind hand judgment.

    `embedders` and `indexes` are {name: embedder} and {name: index over rows}; crop_loader(query) returns the
    garment's crop image. Search is class-filtered. The union of the models' top results per garment becomes the
    candidate list; one opaque cid per distinct catalog row (assigned in shuffled order, so the numbering says
    nothing about a model), the images are written to candidates/<cid>.jpg and the candidates of each garment
    are shuffled. Writes pool.json (the only file the judging page reads: no model name, rank or score) and key.json
    ({cid: {"row_id", "hits": {garment_id: {embedder: rank}}}} plus a "_meta" entry with the seeds used and the
    embedders pooled per garment; never shown to the judge). Returns (pool, key).
    """
    out_dir = Path(out_dir)
    found = _search_hits(sample, embedders, indexes, rows, crop_loader, top)
    pool, key = {"garments": []}, {}
    _assemble(sample, found, embedders, rows, out_dir, seed, pool, key)
    _write_json_atomic(out_dir / "pool.json", pool)
    _write_json_atomic(out_dir / "key.json", key)
    return pool, key


def extend_pool(
    queries, n, embedders, indexes, rows, crop_loader, out_dir, top=5, seed=1
):
    """Add about n new test garments to the pool in out_dir without disturbing it. Returns (pool, key).

    The garments already in pool.json are excluded from the sample (drawn with the new seed); a catalog row that
    already has a cid keeps it and new cids continue after the maximum, so existing cids, candidate images,
    judgments and crop paths stay valid. New garments are appended to pool.json and their hits merged into key.json,
    both written atomically. judgments.json is never touched. The seed must not have been used by this pool.
    """
    out_dir = Path(out_dir)
    pool = json.loads((out_dir / "pool.json").read_text())
    key = json.loads((out_dir / "key.json").read_text())
    seeds = key.get(META, {}).get(
        "seeds", [0]
    )  # a key written before seeds were recorded came from seed 0
    if seed in seeds:
        raise ValueError(
            f"seed {seed} was already used for this pool (seeds used: {seeds}); pass a different --seed"
        )
    sample = sample_garments(
        queries, n, seed, exclude={g["garment_id"] for g in pool["garments"]}
    )
    found = _search_hits(sample, embedders, indexes, rows, crop_loader, top)
    key.setdefault(META, {"seeds": seeds, "pooled": {}})
    _assemble(sample, found, embedders, rows, out_dir, seed, pool, key)
    _write_json_atomic(out_dir / "key.json", key)
    _write_json_atomic(out_dir / "pool.json", pool)
    return pool, key


def add_fused_pool(
    queries,
    embedders,
    indexes,
    rows,
    crop_loader,
    out_dir,
    top=5,
    seed=2,
    depth=fusion.DEPTH,
    k=fusion.RRF_K,
):
    """Pool the reciprocal rank fusion of `embedders` for the garments already in out_dir. Returns (pool, key, stats).

    The fused top `top` of each pooled garment (class-filtered, fused from the models' top `depth`) is added to the
    garment's candidates unless it is there already. A catalog row that has a cid keeps it (also across garments);
    new cids continue after the maximum, in shuffled order. New candidates are appended after the garment's existing
    ones and shuffled among themselves; nothing existing is reordered or removed. key.json gets the fused ranks under
    the name "rrf", `_meta.pooled` gains "rrf" and the seed is recorded; pool.json stays free of model names, ranks and
    scores. Garments already pooled with rrf are left alone. Files are replaced atomically and judgments.json is never
    touched. The seed must not have been used by this pool. stats: new_candidates (to judge), garments (that gain
    some) and pooled (garments pooled with rrf now).
    """
    out_dir = Path(out_dir)
    pool = json.loads((out_dir / "pool.json").read_text())
    key = json.loads((out_dir / "key.json").read_text())
    seeds = key.get(META, {}).get("seeds", [0])
    if seed in seeds:
        raise ValueError(
            f"seed {seed} was already used for this pool (seeds used: {seeds}); pass a different --seed"
        )
    known = {q["garment_id"]: q for q in queries}
    missing = sorted(
        g["garment_id"] for g in pool["garments"] if g["garment_id"] not in known
    )
    if missing:
        raise ValueError(
            f"pooled garments missing from queries.json: {', '.join(missing)}"
        )
    meta = key.setdefault(META, {"seeds": seeds, "pooled": {}})
    todo = [
        g
        for g in pool["garments"]
        if fusion.FUSED not in meta["pooled"].get(g["garment_id"], [])
    ]
    by_class = rows_by_class([row["our_class"] for row in rows])
    fused = {}
    for garment in todo:
        query = known[garment["garment_id"]]
        piece = crop_loader(query)
        vectors = {
            name: embedder.embed([piece]) for name, embedder in embedders.items()
        }
        fused[garment["garment_id"]] = fusion.fused_top(
            indexes, vectors, by_class.get(query["our_class"], []), depth, top, k
        )
    rng = random.Random(seed)
    cid_of = {entry["row_id"]: cid for cid, entry in key.items() if cid != META}
    fresh = sorted(
        {p for found in fused.values() for p in found if rows[p]["id"] not in cid_of}
    )
    rng.shuffle(fresh)
    start = max((int(cid[1:]) for cid in key if cid != META), default=0)
    (out_dir / "candidates").mkdir(parents=True, exist_ok=True)
    for number, position in enumerate(fresh, start + 1):
        cid = f"c{number:04d}"
        cid_of[rows[position]["id"]] = cid
        with Image.open(rows[position]["path"]) as image:
            image.convert("RGB").save(out_dir / "candidates" / f"{cid}.jpg", quality=92)
        key[cid] = {"row_id": rows[position]["id"], "hits": {}}
    added = affected = 0
    for garment in todo:
        garment_id = garment["garment_id"]
        have = {c["cid"] for c in garment["candidates"]}
        new = []
        for rank, position in enumerate(fused[garment_id], 1):
            cid = cid_of[rows[position]["id"]]
            key[cid]["hits"].setdefault(garment_id, {})["rrf"] = rank
            if cid not in have:
                have.add(cid)
                new.append(cid)
        rng.shuffle(new)
        garment["candidates"] += [
            {"cid": cid, "image": f"candidates/{cid}.jpg"} for cid in new
        ]
        added += len(new)
        affected += bool(new)
        if (
            garment_id not in meta["pooled"]
        ):  # a pool recorded before the record existed: take it from the hits
            meta["pooled"][garment_id] = sorted(
                {
                    m
                    for cid, e in key.items()
                    if cid != META
                    for m in e["hits"].get(garment_id, {})
                    if m != fusion.FUSED
                }
            )
        meta["pooled"][garment_id] = sorted({*meta["pooled"][garment_id], fusion.FUSED})
    meta["seeds"] = [*seeds, seed]
    _write_json_atomic(out_dir / "key.json", key)
    _write_json_atomic(out_dir / "pool.json", pool)
    return (
        pool,
        key,
        {"new_candidates": added, "garments": affected, "pooled": len(todo)},
    )
