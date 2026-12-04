"""People tags for the OCEANS snaps: prominence classification, detection wrapper and the jsonl writer."""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/oceans_snaps"))
import people


def box(top, bottom, conf=0.9):
    return {"conf": conf, "xyxy": [10.0, float(top), 50.0, float(bottom)]}


class FakeModel:
    """Stands in for an ultralytics model: returns the configured boxes for any path."""

    def __init__(self, by_name, height=1000):
        self.by_name = by_name
        self.height = height
        self.calls = []

    def predict(self, source, **kwargs):
        self.calls.append((source, kwargs))
        found = self.by_name.get(Path(source).parent.name, [])
        boxes = SimpleNamespace(
            xyxy=np.array([b["xyxy"] for b in found], dtype=np.float32).reshape(-1, 4),
            conf=np.array([b["conf"] for b in found], dtype=np.float32),
        )
        return [SimpleNamespace(boxes=boxes, orig_shape=(self.height, 800))]


class ClassifyTest(unittest.TestCase):
    def test_single(self):
        result = people.classify([box(100, 900)], 1000)
        self.assertEqual(result, {"people": 1, "prominent": 1, "subset": "single"})

    def test_multi_with_two_prominent(self):
        result = people.classify([box(0, 700), box(100, 900)], 1000)
        self.assertEqual(result, {"people": 2, "prominent": 2, "subset": "multi"})

    def test_small_background_people_do_not_count(self):
        result = people.classify([box(100, 900), box(300, 450), box(0, 200)], 1000)
        self.assertEqual(result, {"people": 3, "prominent": 1, "subset": "single"})

    def test_no_people(self):
        self.assertEqual(
            people.classify([], 1000), {"people": 0, "prominent": 0, "subset": "none"}
        )

    def test_only_small_people_is_none(self):
        self.assertEqual(people.classify([box(0, 100)], 1000)["subset"], "none")

    def test_box_exactly_at_threshold_is_prominent(self):
        result = people.classify([box(100, 600)], 1000)
        self.assertEqual(result["prominent"], 1)
        self.assertEqual(result["subset"], "single")

    def test_just_below_threshold_is_not_prominent(self):
        self.assertEqual(people.classify([box(100, 599)], 1000)["prominent"], 0)


class DetectTest(unittest.TestCase):
    def test_returns_boxes_and_height_and_asks_for_people_only(self):
        model = FakeModel({"7": [box(100, 900, 0.8)]}, height=1200)
        boxes, height = people.detect(model, Path("images/7/main.jpg"), conf=0.25)
        self.assertEqual(height, 1200)
        self.assertEqual(len(boxes), 1)
        self.assertAlmostEqual(boxes[0]["conf"], 0.8, places=5)
        self.assertEqual(boxes[0]["xyxy"], [10.0, 100.0, 50.0, 900.0])
        kwargs = model.calls[0][1]
        self.assertEqual(kwargs["classes"], [0])
        self.assertEqual(kwargs["conf"], 0.25)


class TagTest(unittest.TestCase):
    def make_images(self, root, ids):
        for snap_id in ids:
            folder = root / str(snap_id)
            folder.mkdir(parents=True)
            (folder / "main.jpg").write_bytes(b"")
            (folder / "editor1.jpg").write_bytes(b"")

    def test_writes_one_sorted_line_per_snap(self):
        model = FakeModel(
            {"2": [box(100, 900)], "10": [box(0, 700), box(100, 900)], "9": []}
        )
        with TemporaryDirectory() as tmp:
            images = Path(tmp) / "images"
            self.make_images(images, [10, 2, 9])
            out = Path(tmp) / "people.jsonl"
            people.tag(images, out, model)
            lines = [json.loads(line) for line in out.read_text().splitlines()]
        self.assertEqual([line["id"] for line in lines], [2, 9, 10])
        self.assertEqual(
            [line["subset"] for line in lines], ["single", "none", "multi"]
        )
        self.assertEqual(
            set(lines[0]), {"id", "people", "prominent", "subset", "boxes"}
        )
        self.assertEqual(lines[2]["people"], 2)
        self.assertEqual(len(lines[2]["boxes"]), 2)
        self.assertEqual(set(lines[2]["boxes"][0]), {"conf", "xyxy"})
        self.assertEqual(len(model.calls), 3)  # main.jpg only

    def test_rerun_rewrites_the_file(self):
        model = FakeModel({"1": [box(100, 900)]})
        with TemporaryDirectory() as tmp:
            images = Path(tmp) / "images"
            self.make_images(images, [1])
            out = Path(tmp) / "people.jsonl"
            people.tag(images, out, model)
            people.tag(images, out, model)
            self.assertEqual(len(out.read_text().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
