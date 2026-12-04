"""Tag each OCEANS snap with how many people its main photo shows, so evaluations can split single from multi.

A person is prominent when their box is at least PROMINENT of the photo height; small people in the background
do not count towards the subset. Writes people.jsonl, one line per snap id.
"""

import argparse
import json
from pathlib import Path

PROMINENT = 0.5


def classify(boxes, height):
    """Count people and prominent people; subset is single (one prominent), multi (two or more) or none."""
    prominent = sum(
        (box["xyxy"][3] - box["xyxy"][1]) >= PROMINENT * height for box in boxes
    )
    subset = "none" if prominent == 0 else "single" if prominent == 1 else "multi"
    return {"people": len(boxes), "prominent": prominent, "subset": subset}


def predict(model, path, conf=0.3, **options):
    """The ultralytics result for the person class (COCO class 0) of one photo; options go to `model.predict`."""
    return model.predict(str(path), classes=[0], conf=conf, verbose=False, **options)[0]


def detect(model, path, conf=0.3):
    """Person boxes ({"conf", "xyxy"} in pixels) and the photo height, from an ultralytics detection model."""
    result = predict(model, path, conf)
    boxes = [
        {"conf": float(score), "xyxy": [float(v) for v in xyxy]}
        for xyxy, score in zip(result.boxes.xyxy.tolist(), result.boxes.conf.tolist())
    ]
    return boxes, int(result.orig_shape[0])


def tag(images_dir, out_path, model, conf=0.3):
    """Write people.jsonl for every snap folder under images_dir, sorted by id; rewrites the whole file."""
    folders = sorted(
        (p for p in Path(images_dir).iterdir() if (p / "main.jpg").is_file()),
        key=lambda p: int(p.name),
    )
    lines = []
    for folder in folders:
        boxes, height = detect(model, folder / "main.jpg", conf)
        lines.append(
            json.dumps(
                {"id": int(folder.name), **classify(boxes, height), "boxes": boxes}
            )
        )
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("".join(line + "\n" for line in lines))
    return len(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--weights", default="yolo11n.pt")
    parser.add_argument("--conf", type=float, default=0.3)
    args = parser.parse_args()
    from ultralytics import YOLO

    count = tag(args.images, args.out, YOLO(args.weights), args.conf)
    print(f"tagged {count} snaps -> {args.out}")


if __name__ == "__main__":
    main()
