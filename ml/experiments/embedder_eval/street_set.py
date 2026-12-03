"""The street test set: a fixed dev/test split, fine-type relevance, query building and the segmenter street check.

Street queries are garments cut from OCEANS snaps that show one prominent person. Only our 8 street classes exist
there (there is no dress, skirt, shorts or scarf/tie item in the snaps), and the snap's labels decide which classes a
query may take. The photos are licence restricted: everything written here stays under ml/datasets/.
"""

import hashlib
from pathlib import Path

from catalog import ARTICLE_TYPE_TO_CLASS
from queries import best_per_slot, crop, segmenter_queries

STREET_CLASSES = ("footwear", "pants", "top", "outer", "headwear", "sunglasses", "bag", "belt")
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
        raise RuntimeError(f"fine types of {_label!r} are not in the catalog map: {_missing}")


def fine_types(label):
    """The article types of an English label, or None when the label is generic or has no confident type."""
    types = FINE_TYPES.get(label)
    return list(types) if types else None


def split(snap_ids):
    """{id: "dev" | "test"}: ids ordered by sha1(str(id)), the first 25 dev and the rest test. Pure, no seed."""
    ordered = sorted(snap_ids, key=lambda snap_id: hashlib.sha1(str(snap_id).encode()).hexdigest())
    return {snap_id: "dev" if rank < DEV_SNAPS else "test" for rank, snap_id in enumerate(ordered)}


def _single_snaps(snaps, people):
    """The snaps whose main photo shows one prominent person; a snap absent from people is an error."""
    missing = [str(s["id"]) for s in snaps if str(s["id"]) not in people]
    if missing:
        raise ValueError(f"snaps missing from people.jsonl (re-run `just oceans-people`): {', '.join(missing)}")
    return [s for s in snaps if people[str(s["id"])] == "single"]


def _classes(snap):
    """(listed classes, non-ambiguous classes) among the street classes of a snap's mapped items."""
    listed = {i["our_class"] for i in snap["items"] if i.get("our_class") in STREET_CLASSES}
    sure = {i["our_class"] for i in snap["items"] if i.get("our_class") in STREET_CLASSES and not i.get("ambiguous")}
    return listed, sure


def build_queries(snaps, people, segmenter, load_image, crop_style, out_dir,
                  photos_dir=Path("ml/datasets/oceans-snaps/images")):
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
            label = next(i["english"] for i in snap["items"] if i.get("our_class") == query["our_class"] and not i.get("ambiguous"))
            queries.append({
                "garment_id": garment_id, "snap": snap["id"], "split": splits[snap["id"]],
                "our_class": query["our_class"], "label_english": label, "fine_types": fine_types(label),
                "crop": f"crops/{garment_id}.jpg", "score": query["score"],
            })
    return queries, {"skipped_crops": skipped, "snaps": len(singles), "detected": detected}


def segmenter_check(snaps, people, detections_by_snap):
    """{split: {class: {labelled, found, recall, unlisted_detections}}} over the single-person snaps.

    labelled: snaps that list the class with a non-ambiguous item; found: those where the segmenter detected it;
    recall: found / labelled (None without labelled snaps); unlisted_detections: snaps where the class was detected
    but the snap does not list it (a rough false-positive count; an unlisted garment can still be worn).
    """
    singles = _single_snaps(snaps, people)
    splits = split([s["id"] for s in singles])
    out = {name: {c: {"labelled": 0, "found": 0, "unlisted_detections": 0} for c in STREET_CLASSES}
           for name in ("dev", "test")}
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
            cell["recall"] = cell["found"] / cell["labelled"] if cell["labelled"] else None
    return out
