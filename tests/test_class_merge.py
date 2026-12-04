"""Merging two classes must rewrite labels, names and every mask export consistently."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from coolhunter_vision import dataset

NAMES = ["bag", "boots", "footwear", "top"]
CATEGORIES = [
    {"id": i + 1, "name": n, "supercategory": "fashion"} for i, n in enumerate(NAMES)
]


def build_source(root):
    """A tiny prepared dataset with one photo per split."""
    for split, image_id in (("train", 1), ("val", 2)):
        for folder, suffix in (("images", ".jpg"), ("labels", ".txt")):
            (root / folder / split).mkdir(parents=True)
        (root / "images" / split / f"{image_id}.jpg").write_bytes(b"jpg")
        (root / "labels" / split / f"{image_id}.txt").write_text(
            "0 0.1 0.1 0.2 0.1 0.2 0.2\n1 0.3 0.3 0.4 0.3 0.4 0.4\n"
            "2 0.5 0.5 0.6 0.5 0.6 0.6\n3 0.7 0.7 0.8 0.7 0.8 0.8\n"
        )
    (root / "labels" / "train.cache").write_text("cache")
    config = {
        "path": str(root),
        "names": NAMES,
        "train": "images/train",
        "val": "images/val",
    }
    (root / "dataset.yaml").write_text(yaml.safe_dump(config))
    (root / "smoke.yaml").write_text(
        yaml.safe_dump({**config, "train": "smoke-train.txt"})
    )
    (root / "smoke-train.txt").write_text("./images/train/1.jpg\n")
    write_masks(root / "val.masks.json")


def write_masks(path):
    export = {
        "categories": CATEGORIES,
        "images": [{"id": 2, "file_name": "images/val/2.jpg"}],
        "annotations": [
            {"id": n, "image_id": 2, "category_id": n} for n in (1, 2, 3, 4)
        ],
    }
    path.write_text(json.dumps(export))


class MergeClassesTest(unittest.TestCase):
    def merge(self, **options):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        build_source(root / "source")
        arguments = {"merge": ["boots", "footwear"], "into": "footwear", **options}
        dataset.merge_classes(root / "source", root / "merged", **arguments)
        return root / "merged"

    def test_labels_and_names_use_the_new_class_list(self):
        merged = self.merge()
        names = yaml.safe_load((merged / "dataset.yaml").read_text())["names"]
        self.assertEqual(names, ["bag", "footwear", "top"])
        label = (merged / "labels/train/1.txt").read_text().splitlines()
        self.assertEqual([line.split()[0] for line in label], ["0", "1", "1", "2"])
        self.assertEqual(
            label[1].split()[1:], ["0.3", "0.3", "0.4", "0.3", "0.4", "0.4"]
        )

    def test_dataset_files_point_at_the_new_directory(self):
        merged = self.merge()
        for name in ("dataset.yaml", "smoke.yaml"):
            config = yaml.safe_load((merged / name).read_text())
            self.assertEqual(config["path"], str(merged.resolve()))
            self.assertEqual(config["names"], ["bag", "footwear", "top"])
        self.assertTrue((merged / "smoke-train.txt").is_file())

    def test_photos_are_kept_and_caches_are_not(self):
        merged = self.merge()
        self.assertEqual((merged / "images/val/2.jpg").read_bytes(), b"jpg")
        self.assertFalse(list(merged.rglob("*.cache")))

    def test_mask_exports_merge_the_category_and_keep_every_instance(self):
        merged = self.merge()
        export = json.loads((merged / "val.masks.json").read_text())
        self.assertEqual(
            [c["name"] for c in export["categories"]], ["bag", "footwear", "top"]
        )
        footwear = next(
            c["id"] for c in export["categories"] if c["name"] == "footwear"
        )
        self.assertEqual(len(export["annotations"]), 4)
        self.assertEqual(
            [a["category_id"] for a in export["annotations"]],
            [1, footwear, footwear, 4],
        )

    def test_extra_mask_files_are_merged_too(self):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            build_source(base / "source")
            write_masks(base / "cleaned.masks.json")
            dataset.merge_classes(
                base / "source",
                base / "merged",
                merge=["boots", "footwear"],
                into="footwear",
                extra_masks=[base / "cleaned.masks.json"],
            )
            export = json.loads((base / "merged/cleaned.masks.json").read_text())
        self.assertEqual(
            [c["name"] for c in export["categories"]], ["bag", "footwear", "top"]
        )
        self.assertEqual(export["annotations"][1]["category_id"], 3)

    def test_refuses_an_existing_output_directory(self):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            build_source(base / "source")
            (base / "merged").mkdir()
            with self.assertRaisesRegex(ValueError, "already exists"):
                dataset.merge_classes(
                    base / "source",
                    base / "merged",
                    merge=["boots", "footwear"],
                    into="footwear",
                )

    def test_rejects_unknown_class_or_a_target_outside_the_merge(self):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            build_source(base / "source")
            with self.assertRaisesRegex(ValueError, "unknown class"):
                dataset.merge_classes(
                    base / "source", base / "m1", merge=["boots", "hat"], into="boots"
                )
            with self.assertRaisesRegex(ValueError, "into"):
                dataset.merge_classes(
                    base / "source",
                    base / "m2",
                    merge=["boots", "footwear"],
                    into="top",
                )


class MergeCommandTest(unittest.TestCase):
    def test_command_merges_a_dataset_and_extra_masks(self):
        import sys
        from unittest.mock import patch

        from coolhunter_vision import cli

        with TemporaryDirectory() as directory:
            base = Path(directory)
            build_source(base / "source")
            write_masks(base / "cleaned.masks.json")
            argv = [
                "coolhunter-vision",
                "dataset",
                "merge",
                "--source",
                str(base / "source"),
                "--out",
                str(base / "merged"),
                "--merge",
                "boots",
                "footwear",
                "--into",
                "footwear",
                "--masks",
                str(base / "cleaned.masks.json"),
            ]
            with patch.object(sys, "argv", argv):
                cli.main()
            names = yaml.safe_load((base / "merged/dataset.yaml").read_text())["names"]
            self.assertEqual(names, ["bag", "footwear", "top"])
            self.assertTrue((base / "merged/cleaned.masks.json").is_file())


if __name__ == "__main__":
    unittest.main()
