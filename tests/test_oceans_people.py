"""People tags for the OCEANS snaps: prominence classification and the jsonl writer."""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from coolhunter_core.testing import FakeDetectModel, detect_box

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/oceans_snaps"))
import people


class ClassifyTest(unittest.TestCase):
    def test_single(self):
        result = people.classify([detect_box(100, 900)], 1000)
        self.assertEqual(result, {"people": 1, "prominent": 1, "subset": "single"})

    def test_multi_with_two_prominent(self):
        result = people.classify([detect_box(0, 700), detect_box(100, 900)], 1000)
        self.assertEqual(result, {"people": 2, "prominent": 2, "subset": "multi"})

    def test_small_background_people_do_not_count(self):
        result = people.classify(
            [detect_box(100, 900), detect_box(300, 450), detect_box(0, 200)], 1000
        )
        self.assertEqual(result, {"people": 3, "prominent": 1, "subset": "single"})

    def test_no_people(self):
        self.assertEqual(
            people.classify([], 1000), {"people": 0, "prominent": 0, "subset": "none"}
        )

    def test_only_small_people_is_none(self):
        self.assertEqual(people.classify([detect_box(0, 100)], 1000)["subset"], "none")

    def test_box_exactly_at_threshold_is_prominent(self):
        result = people.classify([detect_box(100, 600)], 1000)
        self.assertEqual(result["prominent"], 1)
        self.assertEqual(result["subset"], "single")

    def test_just_below_threshold_is_not_prominent(self):
        self.assertEqual(people.classify([detect_box(100, 599)], 1000)["prominent"], 0)


class TagTest(unittest.TestCase):
    def make_images(self, root, ids):
        for snap_id in ids:
            folder = root / str(snap_id)
            folder.mkdir(parents=True)
            (folder / "main.jpg").write_bytes(b"")
            (folder / "editor1.jpg").write_bytes(b"")

    def test_writes_one_sorted_line_per_snap(self):
        model = FakeDetectModel(
            {
                "2": [detect_box(100, 900)],
                "10": [detect_box(0, 700), detect_box(100, 900)],
                "9": [],
            }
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
        model = FakeDetectModel({"1": [detect_box(100, 900)]})
        with TemporaryDirectory() as tmp:
            images = Path(tmp) / "images"
            self.make_images(images, [1])
            out = Path(tmp) / "people.jsonl"
            people.tag(images, out, model)
            people.tag(images, out, model)
            self.assertEqual(len(out.read_text().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
