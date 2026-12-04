"""Group byte-identical and conservatively matched ModaNet photos."""

import csv
import json
from collections import Counter, defaultdict
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

# Five disjoint bands guarantee candidate lookup at Hamming distance <= 4.
BANDS = ((0, 13), (13, 13), (26, 13), (39, 13), (52, 12))
MAX_HASH_DISTANCE = 4
MAX_RGB_ERROR = 12.0


def signature(payload):
    with Image.open(BytesIO(payload)) as source:
        photo = ImageOps.exif_transpose(source).convert("RGB")
    thumbnail = np.asarray(photo.resize((32, 32), Image.Resampling.LANCZOS))
    gray = cv2.cvtColor(thumbnail, cv2.COLOR_RGB2GRAY)
    coefficients = cv2.dct(gray.astype(np.float32))[:8, :8].ravel()[1:]
    bits = np.packbits(coefficients > np.median(coefficients))
    return int.from_bytes(bits, "little"), thumbnail


def group(annotations: Path, images: Path, output: Path, report: Path):
    if output.exists() or report.exists():
        raise ValueError("choose unused paths for the group inventory and report")
    records = sorted(
        json.loads(annotations.read_bytes())["images"], key=lambda row: row["id"]
    )
    parents = list(range(len(records)))
    buckets = defaultdict(list)
    hashes, thumbnails = [], []
    exact = {}
    links = []

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def join(left, right):
        a, b = sorted((root(left), root(right)))
        parents[b] = a

    for i, record in enumerate(records):
        name = record["file_name"]
        if Path(name).name != name:
            raise ValueError(f"expected a photo basename: {name}")
        payload = (images / name).read_bytes()
        digest = sha256(payload).digest()
        if digest in exact:
            prior = exact[digest]
            join(i, prior)
            links.append(
                {"left": records[prior]["id"], "right": record["id"], "kind": "exact"}
            )
            hashes.append(None)
            thumbnails.append(None)
            continue
        exact[digest] = i
        fingerprint, thumbnail = signature(payload)
        signed = thumbnail.astype(np.int16)
        hashes.append(fingerprint)
        thumbnails.append(signed)
        candidates = set()
        for band, (shift, width) in enumerate(BANDS):
            key = (band, (fingerprint >> shift) & ((1 << width) - 1))
            candidates.update(buckets[key])
            buckets[key].append(i)
        for prior in sorted(candidates):
            distance = (fingerprint ^ hashes[prior]).bit_count()
            if distance > MAX_HASH_DISTANCE:
                continue
            error = float(np.abs(signed - thumbnails[prior]).mean())
            if error <= MAX_RGB_ERROR:
                join(i, prior)
                links.append(
                    {
                        "left": records[prior]["id"],
                        "right": record["id"],
                        "kind": "visual",
                        "hash_distance": distance,
                        "rgb_error": error,
                    }
                )

    groups = [records[root(index)]["id"] for index in range(len(records))]
    sizes = Counter(groups)
    output.parent.mkdir(parents=True, exist_ok=True)
    report.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", newline="") as target:
        writer = csv.writer(target)
        writer.writerow(("image_id", "group_id"))
        writer.writerows(
            (photo["id"], group_id) for photo, group_id in zip(records, groups)
        )
    with report.open("x") as target:
        json.dump(
            {
                "images": len(records),
                "groups": len(sizes),
                "multi_photo_groups": sum(size > 1 for size in sizes.values()),
                "largest_group": max(sizes.values(), default=0),
                "settings": {
                    "max_hash_distance": MAX_HASH_DISTANCE,
                    "max_rgb_error": MAX_RGB_ERROR,
                },
                "links": links,
            },
            target,
            indent=2,
        )
    print(f"Grouped {len(records)} photos into {len(sizes)} groups")
