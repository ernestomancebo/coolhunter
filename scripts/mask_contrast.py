"""Measure local Lab color contrast across COCO instance mask boundaries."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np
from pycocotools import mask as coco_mask


def decode(segmentation, height, width):
    if isinstance(segmentation, list):
        segmentation = coco_mask.merge(
            coco_mask.frPyObjects(segmentation, height, width)
        )
    elif isinstance(segmentation["counts"], list):
        segmentation = coco_mask.frPyObjects(segmentation, height, width)
    return coco_mask.decode(segmentation).astype(bool)


def boundary_pairs(mask, offset):
    """Return inside/outside pixel pairs along local contour normals."""
    contours, _ = cv2.findContours(
        mask.astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE
    )
    height, width = mask.shape
    pairs = []
    for contour in contours:
        points = contour[:, 0].astype(float)
        if len(points) < 5:
            continue
        tangent = np.roll(points, -2, axis=0) - np.roll(points, 2, axis=0)
        length = np.linalg.norm(tangent, axis=1)
        keep = length > 0
        normal = tangent[keep][:, [1, 0]] * [-1, 1] / length[keep, None]
        plus = np.rint(points[keep] + offset * normal).astype(int)
        minus = np.rint(points[keep] - offset * normal).astype(int)
        limits = np.array([width, height])
        valid = ((plus >= 0) & (plus < limits) & (minus >= 0) & (minus < limits)).all(
            axis=1
        )
        plus, minus = plus[valid], minus[valid]
        p_in, m_in = mask[plus[:, 1], plus[:, 0]], mask[minus[:, 1], minus[:, 0]]
        cross = p_in != m_in
        direction = p_in[cross, None]
        pairs.append(
            np.stack(
                [
                    np.where(direction, plus[cross], minus[cross]),
                    np.where(direction, minus[cross], plus[cross]),
                ],
                axis=1,
            )
        )
    if not pairs:
        return np.empty((0, 2, 2), dtype=int)
    return np.unique(np.concatenate(pairs), axis=0)


def summary(prefix, differences, threshold):
    return {
        f"{prefix}_samples": len(differences),
        f"{prefix}_median_delta_e": round(float(np.median(differences)), 2)
        if len(differences)
        else "",
        f"{prefix}_weak_fraction": round(float(np.mean(differences < threshold)), 4)
        if len(differences)
        else "",
    }


def audit(truth, images, labels, errors, offset, threshold):
    names = {category["id"]: category["name"] for category in truth["categories"]}
    by_image = defaultdict(list)
    for annotation in truth["annotations"]:
        if not annotation.get("iscrowd"):
            by_image[annotation["image_id"]].append(annotation)
    for image in truth["images"]:
        annotations = by_image[image["id"]]
        if not any(names[a["category_id"]] in labels for a in annotations):
            continue
        path = images / image["file_name"]
        bgr = cv2.imread(str(path))
        height, width = image["height"], image["width"]
        if bgr is None or bgr.shape[:2] != (height, width):
            raise ValueError(f"missing image or unexpected dimensions: {path}")
        lab = cv2.cvtColor(bgr.astype(np.float32) / 255, cv2.COLOR_BGR2Lab)
        masks = [decode(a["segmentation"], height, width) for a in annotations]
        coverage = np.sum(masks, axis=0, dtype=np.int32)
        for annotation, mask in zip(annotations, masks):
            label = names[annotation["category_id"]]
            if label not in labels:
                continue
            inside, outside = boundary_pairs(mask, offset).transpose(1, 0, 2)
            ox, oy = outside.T
            ix, iy = inside.T
            delta = np.linalg.norm(lab[iy, ix] - lab[oy, ox], axis=1)
            touches_garment = coverage[oy, ox] > 0
            error = errors.get((str(image["id"]), str(annotation["id"])), {})
            x, y, w, h = cv2.boundingRect(mask.astype(np.uint8))
            yield {
                "image_id": image["id"],
                "annotation_id": annotation["id"],
                "image_path": str(path),
                "true_class": label,
                "error_type": error.get("error_type", ""),
                "predicted_class": error.get("predicted_class", ""),
                "mask_pixels": int(mask.sum()),
                "bbox_x": x,
                "bbox_y": y,
                "bbox_w": w,
                "bbox_h": h,
                **summary("boundary", delta, threshold),
                **summary("garment_boundary", delta[touches_garment], threshold),
                "sample_offset_px": offset,
                "weak_delta_e_cutoff": threshold,
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--truth", required=True, type=Path, help="COCO mask export for one split"
    )
    parser.add_argument(
        "--images",
        type=Path,
        default=Path("data/prepared/modanet"),
        help="root for image paths in the mask export",
    )
    parser.add_argument(
        "--label", action="append", required=True, help="class to measure, repeatable"
    )
    parser.add_argument(
        "--errors", type=Path, help="optional error CSV from the same split"
    )
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument(
        "--offset", type=int, default=2, help="sampling distance in source image pixels"
    )
    parser.add_argument(
        "--weak-delta-e",
        type=float,
        default=8,
        help="exploratory Delta E cutoff for weak boundary samples",
    )
    args = parser.parse_args()
    if args.offset < 1 or not np.isfinite(args.weak_delta_e) or args.weak_delta_e <= 0:
        parser.error("offset and weak Delta E cutoff must be positive")
    truth = json.loads(args.truth.read_bytes())
    labels = set(args.label)
    unknown = labels - {category["name"] for category in truth["categories"]}
    if unknown:
        parser.error(f"unknown classes: {', '.join(sorted(unknown))}")
    errors = {}
    if args.errors:
        with args.errors.open(newline="") as source:
            errors = {
                (r["image_id"], r["annotation_id"]): r for r in csv.DictReader(source)
            }
    rows = audit(truth, args.images, labels, errors, args.offset, args.weak_delta_e)
    first = next(rows, None)
    if first is None:
        parser.error("no instances of the selected classes")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    counts = Counter()
    partial = args.out.with_name(f"{args.out.name}.partial")
    with partial.open("w", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=list(first))
        writer.writeheader()
        writer.writerow(first)
        counts[first["true_class"]] += 1
        for row in rows:
            writer.writerow(row)
            counts[row["true_class"]] += 1
    partial.replace(args.out)
    print(f"Wrote {args.out}: {dict(counts)}")


if __name__ == "__main__":
    main()
