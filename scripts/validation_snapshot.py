"""Create a YOLO validation view backed by an existing cleaned mask manifest."""

import argparse
import json
import os
import shutil
from pathlib import Path

import yaml


def prepare(source, output, cleaned):
    source, output = source.resolve(), output.resolve()
    truth = json.loads(cleaned.read_bytes())
    kept = {row["id"] for row in truth["annotations"] if not row["iscrowd"]}
    expected_images = {row["id"] for row in truth["images"]}
    manifest = json.loads((source / "manifest.json").read_bytes())
    val = [row for row in manifest if row["split"] == "val"]
    if {row["image_id"] for row in val} != expected_images:
        raise ValueError(
            "cleaned validation masks do not match the frozen validation photos"
        )
    if not kept.issubset({ident for row in val for ident in row["annotation_ids"]}):
        raise ValueError("cleaned validation masks contain unknown annotation IDs")

    output.mkdir(exist_ok=False, parents=True)
    (output / "images/val").mkdir(parents=True)
    (output / "labels/val").mkdir(parents=True)
    written = 0
    for row in val:
        image = Path(row["prepared_image"])
        os.link(source / image, output / image)
        label = Path("labels/val") / image.with_suffix(".txt").name
        lines = (source / label).read_text().splitlines(keepends=True)
        selected = [
            line
            for ident, line in zip(row["annotation_ids"], lines, strict=True)
            if ident in kept
        ]
        (output / label).write_text("".join(selected))
        written += len(selected)
    if written != len(kept):
        raise ValueError(f"expected {len(kept)} cleaned YOLO labels, wrote {written}")
    config = yaml.safe_load((source / "dataset.yaml").read_text())
    config.update(
        {
            "path": str(output),
            "train": str(source / "images/train"),
            "val": "images/val",
        }
    )
    config.pop("test", None)
    (output / "dataset.yaml").write_text(yaml.safe_dump(config))
    shutil.copy2(source / "manifest.json", output / "manifest.json")
    shutil.copy2(source / "splits.csv", output / "splits.csv")
    print(f"Prepared {len(val)} validation photos with {written} labels", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("source", "output", "cleaned"):
        parser.add_argument(f"--{option}", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.output, args.cleaned)
