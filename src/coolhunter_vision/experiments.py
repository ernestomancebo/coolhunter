"""Persist mask predictions, timing and comparisons for segmentation runs."""

import json
from pathlib import Path
from statistics import median
from time import perf_counter


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def evaluate(
    model,
    truth_path,
    images,
    output,
    device,
    imgsz,
    *,
    name,
    gallery,
    original_truth=None,
    clahe=None,
    gamma=False,
):
    import cv2

    from . import contrast
    from .metrics import encode, score

    def source(photo):
        path = str(images / photo["file_name"])
        if clahe is None and not gamma:
            return path
        image = cv2.imread(path)
        if clahe is not None:
            image = contrast.enhance(image, **clahe)
        return contrast.brighten_dark(image) if gamma else image

    from .review import gallery as render_gallery

    truth = json.loads(truth_path.read_bytes())
    categories = {category["name"]: category["id"] for category in truth["categories"]}
    if set(model.names.values()) != categories.keys():
        raise ValueError("model and ground truth have different category names")

    settings = {
        "device": device,
        "imgsz": imgsz,
        "retina_masks": True,
        "conf": 0.001,
        "max_det": 300,
        "verbose": False,
    }
    # Warm up the predictor before measuring one-photo latency.
    photos = truth["images"]
    if not photos:
        raise ValueError("evaluation needs at least one photo")
    model.predict(source(photos[0]), **settings)
    predictions = []
    latency = []
    for photo in photos:
        start = perf_counter()
        result = model.predict(source(photo), **settings)[0]
        if result.masks is not None:
            boxes = result.boxes.cpu()
            for binary, cls, confidence in zip(
                result.masks.data.cpu().numpy(), boxes.cls.tolist(), boxes.conf.tolist()
            ):
                predictions.append(
                    {
                        "image_id": photo["id"],
                        "category_id": categories[model.names[int(cls)]],
                        "score": confidence,
                        "segmentation": encode(binary),
                    }
                )
        latency.append({"image_id": photo["id"], "ms": (perf_counter() - start) * 1000})

    report = score(truth, predictions)
    report.update(
        {
            "run": name,
            "prediction_settings": settings,
            "clahe": clahe,
            "gamma": gamma,
            "per_photo_ms": latency,
            "median_photo_ms": median(row["ms"] for row in latency),
        }
    )
    output.mkdir(parents=True, exist_ok=True)
    write_json(output / "predictions.json", predictions)
    write_json(output / "metrics.json", report)
    if original_truth:
        original = json.loads(original_truth.read_bytes())
        write_json(output / "original-metrics.json", score(original, predictions))
    if gallery:
        render_gallery(truth, images, output / "failures", predictions)
    return report


def compare(baseline, candidate):
    if baseline["ground_truth_sha256"] != candidate["ground_truth_sha256"]:
        raise ValueError("runs were scored on different ground truth")
    left, right = baseline["mask_map50_95"], candidate["mask_map50_95"]
    if left is None or right is None:
        raise ValueError("comparison needs labeled instances")
    return {
        "baseline": left,
        "candidate": right,
        "delta": right - left,
        "images": baseline["images"],
        "instances": baseline["instances"],
        "median_photo_ms": {
            "baseline": baseline["median_photo_ms"],
            "candidate": candidate["median_photo_ms"],
        },
        "classes": {
            label: {
                "instances": before["instances"],
                **{
                    metric: {
                        "baseline": before[metric],
                        "candidate": candidate["classes"][label][metric],
                        "delta": (
                            candidate["classes"][label][metric] - before[metric]
                            if before[metric] is not None
                            else None
                        ),
                    }
                    for metric in ("mask_ap50_95", "recall50")
                },
            }
            for label, before in baseline["classes"].items()
        },
    }


def compare_runs(args):
    baseline, candidate, street_baseline, street_candidate = (
        json.loads(path.read_bytes())
        for path in (
            args.baseline,
            args.candidate,
            args.street_baseline,
            args.street_candidate,
        )
    )
    if (
        baseline["run"] != street_baseline["run"]
        or candidate["run"] != street_candidate["run"]
    ):
        raise ValueError(
            "validation and street reports must use the same checkpoint and settings"
        )
    if baseline["ground_truth_sha256"] == street_baseline["ground_truth_sha256"]:
        raise ValueError("street and validation sets must be independent")
    validation = compare(baseline, candidate)
    street = compare(street_baseline, street_candidate)
    keep_candidate = validation["delta"] > 1e-12 or (
        abs(validation["delta"]) <= 1e-12
        and candidate["median_photo_ms"] < baseline["median_photo_ms"]
    )
    with args.out.open("x") as output:
        json.dump(
            {
                "selected": "candidate" if keep_candidate else "baseline",
                "validation": validation,
                "street": street,
            },
            output,
            indent=2,
        )
    print(f"Saved comparison to {args.out}")


def checkpoint_identity(path, device, imgsz):
    from hashlib import file_digest

    with Path(path).open("rb") as checkpoint:
        digest = file_digest(checkpoint, "sha256").hexdigest()
    return {"checkpoint_sha256": digest, "device": device, "imgsz": imgsz}
