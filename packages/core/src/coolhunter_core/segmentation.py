"""Query crops for the embedder evaluation: cut a garment out of a photo, from ground truth or a segmenter.

A query is {"photo": str, "our_class": str, "mask": bool HxW at the original photo size, "score": float}.
Only our 12 classes are ever returned.
"""

import json
import random
import warnings
from pathlib import Path

import numpy as np
from PIL import Image
from pycocotools import mask as mask_utils

OUR_CLASSES = frozenset(
    {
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
    }
)


def crop(image, mask, style, pad=0.05, fill=(128, 128, 128), min_side=32):
    """Crop the mask's padded bounding box; None when the mask is empty or its box is under min_side."""
    if style not in ("masked", "rect"):
        raise ValueError(f"unknown crop style: {style!r}")
    image = image.convert("RGB")
    mask = np.asarray(mask, dtype=bool)
    if mask.shape != (image.height, image.width):
        raise ValueError(
            f"mask shape {mask.shape} does not match image size {(image.height, image.width)}"
        )
    rows = np.flatnonzero(mask.any(axis=1))
    if rows.size == 0:
        return None
    cols = np.flatnonzero(mask.any(axis=0))
    top, bottom, left, right = (
        int(rows[0]),
        int(rows[-1]) + 1,
        int(cols[0]),
        int(cols[-1]) + 1,
    )
    height, width = bottom - top, right - left
    if min(height, width) < min_side:
        return None
    dy, dx = round(height * pad), round(width * pad)
    top, bottom = max(0, top - dy), min(image.height, bottom + dy)
    left, right = max(0, left - dx), min(image.width, right + dx)
    pixels = np.asarray(image)[top:bottom, left:right]
    if style == "masked":
        pixels = np.where(
            mask[top:bottom, left:right, None], pixels, np.array(fill, dtype=np.uint8)
        )
    return Image.fromarray(pixels.astype(np.uint8))


def modanet_queries(truth, images_root, per_class, seed=0):
    """Ground-truth queries from a COCO-like file with RLE masks; images_root is for callers to open photos."""
    data = json.loads(Path(truth).read_text())
    names = {c["id"]: c["name"] for c in data["categories"]}
    files = {i["id"]: i["file_name"] for i in data["images"]}
    by_class = {}
    for ann in sorted(data["annotations"], key=lambda a: a["id"]):
        name = names.get(ann["category_id"])
        if (
            ann.get("iscrowd")
            or name not in OUR_CLASSES
            or ann["image_id"] not in files
        ):
            continue
        by_class.setdefault(name, []).append(ann)
    rng = random.Random(seed)
    out = []
    for name in sorted(by_class):
        anns = by_class[name]
        chosen = anns if len(anns) <= per_class else rng.sample(anns, per_class)
        for ann in chosen:
            seg = ann["segmentation"]
            with warnings.catch_warnings():
                # pycocotools' decode trips a NumPy 2 copy= deprecation inside its own Cython code
                warnings.simplefilter("ignore", DeprecationWarning)
                mask = mask_utils.decode(
                    {"size": seg["size"], "counts": seg["counts"]}
                ).astype(bool)
            out.append(
                {
                    "photo": files[ann["image_id"]],
                    "our_class": name,
                    "mask": mask,
                    "score": 1.0,
                }
            )
    return out


def source_queries(model, source, conf=0.25, label=None):
    """Queries from one source (a path or a PIL image) through a loaded ultralytics segmentation model, highest score
    first. Masks are at the source's own resolution (retina masks); `label` is the "photo" of each query (default: the
    source as text)."""
    result = model.predict(source, conf=conf, retina_masks=True, verbose=False)[0]
    if result.masks is None:
        return []
    masks = result.masks.data.cpu().numpy() > 0.5
    classes = result.boxes.cls.cpu().numpy()
    scores = result.boxes.conf.cpu().numpy()
    found = []
    for mask, cls, score in zip(masks, classes, scores):
        name = model.names[int(cls)]
        if name in OUR_CLASSES:
            found.append(
                {
                    "photo": str(source if label is None else label),
                    "our_class": name,
                    "mask": mask,
                    "score": float(score),
                }
            )
    return sorted(found, key=lambda q: -q["score"])


def segmenter_queries(model, photos, conf=0.25):
    """Queries from a loaded ultralytics segmentation model; per photo, highest score first."""
    out = []
    for photo in photos:
        source = photo if isinstance(photo, Image.Image) else str(photo)
        out.extend(source_queries(model, source, conf, photo))
    return out


def best_per_slot(queries):
    """Keep the highest-confidence query for each class (the first one on a tie)."""
    best = {}
    for query in queries:
        kept = best.get(query["our_class"])
        if kept is None or query["score"] > kept["score"]:
            best[query["our_class"]] = query
    return list(best.values())
