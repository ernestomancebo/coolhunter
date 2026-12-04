"""Prepare the selected ModaNet images using an explicit, group-safe split."""

import csv
import json
import os
import shutil
from collections import defaultdict
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory


def read_splits(path, required=("train", "val")):
    rows = {}
    groups = {}
    with path.open(newline="") as source:
        reader = csv.DictReader(source)
        if not {"image_id", "group_id", "split"}.issubset(reader.fieldnames or []):
            raise ValueError(f"{path} needs image_id,group_id,split columns")
        for row in reader:
            image_id = int(row["image_id"])
            group, split = row["group_id"].strip(), row["split"].strip()
            if image_id in rows or not group or split not in ("train", "val", "test"):
                raise ValueError(f"invalid or duplicate split row for image {image_id}")
            if groups.setdefault(group, split) != split:
                raise ValueError(f"group {group!r} crosses splits")
            rows[image_id] = (group, split)
    missing = set(required) - set(groups.values())
    if missing:
        raise ValueError(f"missing required splits: {', '.join(sorted(missing))}")
    return rows


def freeze(groups, output, seed):
    """Assign whole groups in a reproducible 80/10/10 split."""
    from random import Random

    members = defaultdict(list)
    seen = set()
    with groups.open(newline="") as source:
        reader = csv.DictReader(source)
        if not {"image_id", "group_id"}.issubset(reader.fieldnames or []):
            raise ValueError("group inventory needs image_id,group_id columns")
        for row in reader:
            image_id, group = int(row["image_id"]), row["group_id"].strip()
            if image_id in seen or not group:
                raise ValueError(f"invalid or duplicate grouping for image {image_id}")
            seen.add(image_id)
            members[group].append(image_id)
    ordered = sorted(members)
    if len(ordered) < 3:
        raise ValueError("freezing requires at least three independent groups")
    Random(seed).shuffle(ordered)
    held_back = max(1, round(len(ordered) / 10))
    split_names = ["test"] * held_back + ["val"] * held_back
    split_names.extend(["train"] * (len(ordered) - len(split_names)))
    destination = {
        image_id: (group, split)
        for group, split in zip(ordered, split_names)
        for image_id in members[group]
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", newline="") as target:
        writer = csv.writer(target)
        writer.writerow(("image_id", "group_id", "split"))
        writer.writerows(
            (image_id, *destination[image_id]) for image_id in sorted(destination)
        )


def export_masks(stage, members, categories, by_id, instances, manifest):
    from .metrics import rasterize

    for split in members:
        records = (
            manifest
            if split == "all"
            else (row for row in manifest if row["split"] == split)
        )
        export = {"images": [], "annotations": [], "categories": categories}
        for row in records:
            image_id = row["image_id"]
            image = {
                **by_id[image_id],
                "file_name": row["prepared_image"],
                "source_file_name": row["file_name"],
            }
            export["images"].append(image)
            export["annotations"].extend(
                rasterize(obj, image) for obj in instances[image_id]
            )
        (stage / f"{split}.masks.json").write_text(json.dumps(export))


def yolo_label(annotation, classes, image):
    import numpy as np

    polygons = annotation["segmentation"]
    if not isinstance(polygons, list) or not polygons:
        raise ValueError(f"expected polygons on annotation {annotation['id']}")
    if any(len(p) < 6 or len(p) % 2 for p in polygons):
        raise ValueError(f"invalid polygon on annotation {annotation['id']}")
    if len(polygons) == 1:
        points = np.asarray(polygons[0]).reshape(-1, 2)
    else:
        from ultralytics.data.converter import merge_multi_segment

        points = np.concatenate(merge_multi_segment(polygons))
    normalized = (points / [image["width"], image["height"]]).clip(0, 1)
    coordinates = " ".join(f"{n:.8f}" for n in normalized.flat)
    return f"{classes[annotation['category_id']]} {coordinates}\n"


def prepare(annotations: Path, images: Path, splits: Path, out: Path):
    import yaml
    from PIL import Image

    out = out.resolve()
    if out.exists():
        raise ValueError(
            f"{out} already exists; choose a new --out to prepare another snapshot"
        )
    selected = read_splits(splits)
    coco = json.loads(annotations.read_bytes())
    by_id = {im["id"]: im for im in coco["images"]}
    missing = selected.keys() - by_id.keys()
    if missing:
        raise ValueError(f"split contains unknown image ID {min(missing)}")
    categories = sorted(coco["categories"], key=lambda c: c["id"])
    classes = {c["id"]: i for i, c in enumerate(categories)}
    instances = defaultdict(list)
    for obj in coco["annotations"]:
        if obj["image_id"] in selected:
            instances[obj["image_id"]].append(obj)

    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "snapshot"
        members = defaultdict(list)
        manifest = []
        split_by_digest = {}
        image_root = images.resolve()
        for image_id, (group, split) in sorted(selected.items()):
            image = by_id[image_id]
            source = (image_root / image["file_name"]).resolve()
            if not source.is_relative_to(image_root):
                raise ValueError(f"image {image_id} is outside {image_root}")
            with Image.open(source) as photo:
                if photo.size != (image["width"], image["height"]):
                    raise ValueError(f"dimensions differ for {source}")
            with source.open("rb") as photo:
                digest = file_digest(photo, "sha256").hexdigest()
            if split_by_digest.setdefault(digest, split) != split:
                raise ValueError(f"duplicate image {image_id} crosses splits")
            relative = Path("images") / split / f"{image_id}{source.suffix.lower()}"
            target = stage / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(source, target)
            except OSError:
                shutil.copyfile(source, target)
            label = stage / "labels" / split / f"{image_id}.txt"
            label.parent.mkdir(parents=True, exist_ok=True)
            objs = [o for o in instances[image_id] if not o.get("iscrowd")]
            label.write_text("".join(yolo_label(o, classes, image) for o in objs))
            members[split].append(relative)
            manifest.append(
                {
                    "image_id": image_id,
                    "group_id": group,
                    "split": split,
                    "file_name": image["file_name"],
                    "prepared_image": str(relative),
                    "image_sha256": digest,
                    "annotation_ids": [o["id"] for o in objs],
                }
            )

        config = {"path": str(out), "names": [c["name"] for c in categories]}
        config.update({split: f"images/{split}" for split in members})
        (stage / "dataset.yaml").write_text(yaml.safe_dump(config))
        for split in ("train", "val"):
            filename = f"smoke-{split}.txt"
            (stage / filename).write_text(
                "".join(f"./{p}\n" for p in members[split][:2])
            )
            config[split] = filename
        (stage / "smoke.yaml").write_text(yaml.safe_dump(config))
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2))
        shutil.copyfile(splits, stage / "splits.csv")
        export_masks(stage, [*members, "all"], categories, by_id, instances, manifest)
        stage.rename(out)
    print(f"Prepared {len(manifest)} images at {out}")


def import_street(annotations, images, output, taxonomy):
    """Rasterize separately annotated street photos with the frozen label mapping."""
    from PIL import Image

    from .metrics import rasterize

    street = json.loads(annotations.read_bytes())
    classes = json.loads(taxonomy.read_bytes())["categories"]
    class_ids = {c["name"]: c["id"] for c in classes}
    mapping = {c["id"]: class_ids.get(c["name"]) for c in street["categories"]}
    by_id = {}
    root = images.resolve()
    for image in street["images"]:
        path = (root / image["file_name"]).resolve()
        if not path.is_relative_to(root) or image["id"] in by_id:
            raise ValueError(f"invalid or repeated street photo: {image['file_name']}")
        with Image.open(path) as photo:
            if photo.size != (image["width"], image["height"]):
                raise ValueError(f"dimensions differ for {path}")
        by_id[image["id"]] = image
    if not by_id:
        raise ValueError("street set needs at least one photo")
    objects = []
    annotation_ids = set()
    for obj in street["annotations"]:
        category = mapping.get(obj["category_id"])
        if (
            category is None
            or obj["image_id"] not in by_id
            or obj["id"] in annotation_ids
        ):
            raise ValueError(f"invalid street annotation {obj['id']}")
        annotation_ids.add(obj["id"])
        objects.append(
            rasterize({**obj, "category_id": category}, by_id[obj["image_id"]])
        )
    with output.open("x") as destination:
        json.dump(
            {**street, "categories": classes, "annotations": objects}, destination
        )


def merge_masks(path, merge, into, target):
    """Rewrite one COCO mask export so every class in `merge` becomes `into`."""
    export = json.loads(path.read_bytes())
    ids = {c["name"]: c["id"] for c in export["categories"]}
    keep = ids[into]
    absorbed = {ids[name]: keep for name in merge}
    export["categories"] = [
        c for c in export["categories"] if c["id"] == keep or c["id"] not in absorbed
    ]
    for annotation in export["annotations"]:
        annotation["category_id"] = absorbed.get(
            annotation["category_id"], annotation["category_id"]
        )
    target.write_text(json.dumps(export))


def merge_classes(source: Path, out: Path, *, merge, into, extra_masks=()):
    """Copy a prepared dataset, treating every class in `merge` as the single class `into`."""
    import yaml

    source, out = source.resolve(), out.resolve()
    if out.exists():
        raise ValueError(f"{out} already exists; choose a new --out")
    names = yaml.safe_load((source / "dataset.yaml").read_text())["names"]
    unknown = [name for name in merge if name not in names]
    if unknown:
        raise ValueError(f"unknown class {', '.join(unknown)}")
    if into not in merge:
        raise ValueError("--into must be one of the merged classes")
    # The merged class takes the place of the first class that was merged.
    first = min(names.index(name) for name in merge)
    new_names = [
        into if i == first else name
        for i, name in enumerate(names)
        if i == first or name not in merge
    ]
    index = {old: new_names.index(into if old in merge else old) for old in names}
    mapping = {i: index[name] for i, name in enumerate(names)}

    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "snapshot"
        for path in sorted(source.rglob("*")):
            relative = path.relative_to(source)
            if path.is_dir() or path.suffix == ".cache":
                continue
            target = stage / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if relative.parts[0] == "labels":
                lines = (line.split(" ", 1) for line in path.read_text().splitlines())
                target.write_text(
                    "".join(f"{mapping[int(cls)]} {rest}\n" for cls, rest in lines)
                )
            elif path.name.endswith(".masks.json"):
                merge_masks(path, merge, into, target)
            elif path.suffix == ".yaml":
                config = yaml.safe_load(path.read_text())
                config.update({"path": str(out), "names": new_names})
                target.write_text(yaml.safe_dump(config))
            else:
                try:
                    os.link(path, target)
                except OSError:
                    shutil.copyfile(path, target)
        for path in extra_masks:
            merge_masks(Path(path), merge, into, stage / Path(path).name)
        stage.rename(out)
    print(f"Merged {', '.join(merge)} into {into}: {len(new_names)} classes at {out}")
