"""Render mask overlays and index optionally sampled image-level failures."""

import json
from collections import Counter, defaultdict

from PIL import Image, ImageDraw
from pycocotools import mask


def paint(path, objects, labels, color):
    with Image.open(path) as source:
        photo = source.convert("RGB")
    draw = ImageDraw.Draw(photo)
    captions = []
    for obj in objects:
        rle = obj["segmentation"]
        photo.paste(color, mask=Image.fromarray(mask.decode(rle) * 105))
        left, top, _, _ = mask.toBbox(rle)
        captions.append((left, top, labels[obj["category_id"]]))
    for left, top, label in captions:
        draw.text((left, top), label, fill="white", stroke_width=2, stroke_fill="black")
    return photo


def gallery(truth, root, output, predictions=None, limit=30):
    labels = {c["id"]: c["name"] for c in truth["categories"]}
    expected, detected = defaultdict(list), defaultdict(list)
    for obj in truth["annotations"]:
        if not obj["iscrowd"]:
            expected[obj["image_id"]].append(obj)
    for obj in sorted(predictions or [], key=lambda obj: -obj["score"]):
        if obj["score"] >= 0.25:
            detected[obj["image_id"]].append(obj)

    output.mkdir(parents=True, exist_ok=False)
    sampled_categories = set()
    issue_counts = Counter()
    missed_by_size = Counter()
    samples = []
    for image in truth["images"]:
        image_id = image["id"]
        objects, candidates = expected[image_id], detected[image_id]
        if predictions is None:
            new_categories = {
                obj["category_id"] for obj in objects
            } - sampled_categories
            if not new_categories:
                continue
            sampled_categories.update(new_categories)
            flags = [labels[category] for category in sorted(new_categories)]
        else:
            flags, missed = failures(objects, candidates)
            issue_counts.update(flags)
            for obj in missed:
                area = obj["area"]
                size = (
                    "small" if area < 32**2 else "medium" if area < 96**2 else "large"
                )
                missed_by_size[size] += 1
            if not flags or len(samples) >= limit:
                continue
        source = root / image["file_name"]
        panel = paint(source, objects, labels, (24, 180, 112))
        if predictions is not None:
            inferred = paint(source, candidates, labels, (225, 91, 30))
            pair = Image.new("RGB", (panel.width * 2, panel.height))
            pair.paste(panel, (0, 0))
            pair.paste(inferred, (inferred.width, 0))
            panel = pair
        filename = f"{image_id}.jpg"
        panel.save(output / filename)
        samples.append({"image_id": image_id, "file": filename, "flags": flags})
    (output / "index.json").write_text(
        json.dumps(
            {
                "samples": samples,
                "missing_classes": (
                    sorted(labels[c] for c in labels.keys() - sampled_categories)
                    if predictions is None
                    else []
                ),
                "images_by_issue": dict(issue_counts),
                "missed_instances_by_coco_area": dict(missed_by_size),
            },
            indent=2,
        )
    )


def failures(objects, candidates):
    if not candidates:
        return (["miss"] if objects else []), objects
    if not objects:
        return ["extra_prediction"], []
    ground = [obj["segmentation"] for obj in objects]
    predicted = [obj["segmentation"] for obj in candidates]
    overlaps = mask.iou(predicted, ground, [0] * len(objects))
    flags = set()
    unmatched = set(range(len(objects)))
    for prediction, row in zip(candidates, overlaps):
        # Crowd IoU divides by the detection area. Reverse the order for ground-truth coverage.
        covered = mask.iou(ground, [prediction["segmentation"]], [1])[:, 0]
        if sum(covered >= 0.5) > 1:
            flags.add("possible_merged_layers")
        matches = [
            i
            for i in unmatched
            if row[i] >= 0.5 and objects[i]["category_id"] == prediction["category_id"]
        ]
        if matches:
            unmatched.remove(max(matches, key=lambda i: (row[i], -i)))
        elif any(
            row[i] >= 0.5 and obj["category_id"] != prediction["category_id"]
            for i, obj in enumerate(objects)
        ):
            flags.add("label_error")
        else:
            flags.add("extra_prediction")
    if unmatched:
        flags.add("miss")
    return sorted(flags), [objects[i] for i in sorted(unmatched)]
