"""Score original-resolution instance masks with the COCO segmentation evaluator."""

import json
from collections import Counter
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO

import numpy as np
from pycocotools import mask
from pycocotools.coco import COCO
from pycocotools.cocoeval import COCOeval


def encode(binary):
    rle = mask.encode(np.asfortranarray(binary, dtype=np.uint8))
    rle["counts"] = rle["counts"].decode("ascii")
    return rle


def rasterize(annotation, image):
    polygons = annotation["segmentation"]
    rle = mask.merge(mask.frPyObjects(polygons, image["height"], image["width"]))
    rle["counts"] = rle["counts"].decode("ascii")
    return {
        **annotation,
        "segmentation": rle,
        "iscrowd": annotation.get("iscrowd", 0),
        "area": int(mask.area(rle)),
        "bbox": mask.toBbox(rle).tolist(),
    }


def average(values):
    valid = values[values >= 0]
    return float(valid.mean()) if valid.size else None


def sample_polygons(truth, per_class):
    by_id = {image["id"]: image for image in truth["images"]}
    counts = Counter()
    annotations = []
    for obj in truth["annotations"]:
        category = obj["category_id"]
        if obj.get("iscrowd") or counts[category] >= per_class:
            continue
        instance = rasterize(obj, by_id[obj["image_id"]])
        if instance["area"]:
            annotations.append(instance)
            counts[category] += 1
        if (
            len(counts) == len(truth["categories"])
            and min(counts.values()) >= per_class
        ):
            break
    ids = {obj["image_id"] for obj in annotations}
    return {
        "images": [by_id[i] for i in sorted(ids)],
        "categories": truth["categories"],
        "annotations": annotations,
    }


def score(truth, predictions):
    ground_truth = COCO()
    # COCOeval reserves zero as the unmatched sentinel. Keep source IDs in the export.
    ground_truth.dataset = {
        **truth,
        "annotations": [
            {**obj, "id": index} for index, obj in enumerate(truth["annotations"], 1)
        ],
    }
    detected = COCO()
    image_ids = {image["id"] for image in truth["images"]}
    categories = sorted(truth["categories"], key=lambda category: category["id"])
    category_ids = {category["id"] for category in categories}
    shapes = {
        image["id"]: [image["height"], image["width"]] for image in truth["images"]
    }
    detections = []
    for index, prediction in enumerate(predictions, 1):
        image_id = prediction["image_id"]
        category_id = prediction["category_id"]
        rle = prediction["segmentation"]
        if image_id not in image_ids or category_id not in category_ids:
            raise ValueError(
                f"unknown prediction image or category: {image_id}, {category_id}"
            )
        if rle["size"] != shapes[image_id]:
            raise ValueError(f"prediction mask dimensions differ for image {image_id}")
        detections.append(
            {
                **prediction,
                "id": index,
                "iscrowd": 0,
                "area": int(mask.area(rle)),
                "bbox": mask.toBbox(rle).tolist(),
            }
        )
    detected.dataset = {**truth, "annotations": detections}
    with redirect_stdout(StringIO()):
        ground_truth.createIndex()
        detected.createIndex()
        evaluator = COCOeval(ground_truth, detected, "segm")
        evaluator.evaluate()
        evaluator.accumulate()

    instances = [obj for obj in truth["annotations"] if not obj["iscrowd"]]
    usable = Counter(obj["category_id"] for obj in instances)
    by_area = evaluator.eval["precision"][:, :, :, :, -1]
    recall_by_area = evaluator.eval["recall"][:, :, :, -1]
    precision = by_area[:, :, :, 0]
    recall = recall_by_area[:, :, 0]
    ap75_index = int(np.flatnonzero(np.isclose(evaluator.params.iouThrs, 0.75))[0])
    return {
        "ground_truth_sha256": sha256(
            json.dumps(truth, sort_keys=True).encode()
        ).hexdigest(),
        "images": len(image_ids),
        "instances": usable.total(),
        "predictions": len(predictions),
        "mask_map50_95": average(precision),
        "mask_map50": average(precision[0]),
        "mask_map75": average(precision[ap75_index]),
        "by_area": {
            label: {
                "instances": sum(low <= obj["area"] <= high for obj in instances),
                "mask_ap50_95": average(by_area[:, :, :, index]),
                "recall50": average(recall_by_area[0, :, index]),
            }
            for index, (label, (low, high)) in enumerate(
                zip(evaluator.params.areaRngLbl, evaluator.params.areaRng, strict=True)
            )
            if label != "all"
        },
        "classes": {
            category["name"]: {
                "instances": usable[category["id"]],
                "mask_ap50_95": average(precision[:, :, index]),
                "recall50": average(recall[0, index : index + 1]),
            }
            for index, category in enumerate(categories)
        },
    }


def prove(truth):
    categories = [category["id"] for category in truth["categories"]]
    if len(categories) < 2:
        raise ValueError("evaluator proof needs at least two categories")
    copied = [
        {key: obj[key] for key in ("image_id", "category_id", "segmentation")}
        | {"score": 1.0}
        for obj in truth["annotations"]
        if not obj["iscrowd"]
    ]
    wrong = [
        {
            **obj,
            "category_id": categories[
                (categories.index(obj["category_id"]) + 1) % len(categories)
            ],
        }
        for obj in copied
    ]
    results = {
        "copied": score(truth, copied),
        "missing": score(truth, copied[::2] if len(copied) > 1 else []),
        "wrong_labels": score(truth, wrong),
    }
    perfect = results["copied"]["mask_map50_95"]
    if perfect is None or not np.isclose(perfect, 1):
        raise ValueError("copied ground truth did not score 1.0")
    if not all(
        results[name]["mask_map50_95"] < perfect for name in ("missing", "wrong_labels")
    ):
        raise ValueError(
            "evaluator failed to penalize missing garments or wrong labels"
        )
    return results
