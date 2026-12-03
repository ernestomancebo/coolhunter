"""outfit-build: photos, masks, the page's data.json (no predictions in it) and predictions.json from fake models."""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from embedder_fakes import BoxSegmenter, FakePersonModel
from PIL import Image

ROOT = Path(__file__).parents[1] / "ml/experiments"
sys.path[:0] = [str(ROOT / "embedder_eval"), str(ROOT / "outfit_assembly")]
import outfit_build
import run

SHAPE = (200, 200)
PEOPLE = [(0, 0, 100, 200, 0.9), (100, 0, 200, 200, 0.8)]
# (class id, score, (top, bottom, left, right)); ids 0 top, 1 pants, 2 dress, 3 skirt
DETECTIONS = [(0, 0.9, (40, 100, 10, 90)), (0, 0.8, (40, 100, 110, 190)), (1, 0.7, (120, 190, 20, 80)),
              (0, 0.5, (45, 95, 15, 85)), (3, 0.4, (130, 180, 60, 140))]


class OutfitBuildTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.photos = []
        for snap in ("12", "5"):
            folder = self.root / "images" / snap
            folder.mkdir(parents=True)
            Image.new("RGB", (SHAPE[1], SHAPE[0]), (30, 60, 90)).save(folder / "main.jpg")
            self.photos.append(folder / "main.jpg")
        self.out = self.root / "out"

    def build(self, detections=DETECTIONS, people=PEOPLE, photos=None):
        segmenter = BoxSegmenter(detections, SHAPE)
        persons = FakePersonModel(people, SHAPE)
        count = outfit_build.build(self.photos if photos is None else photos, segmenter, persons, self.out)
        return count, segmenter, persons

    def data(self):
        return json.loads((self.out / "data.json").read_text())

    def test_layout_and_schema(self):
        count, segmenter, persons = self.build()
        self.assertEqual(count, 2)
        self.assertEqual(segmenter.calls, 2)
        self.assertEqual(len(persons.calls), 2)
        data = self.data()
        self.assertEqual(set(data), {"snaps"})
        self.assertEqual([s["snap"] for s in data["snaps"]], ["12", "5"])  # the order given
        snap = data["snaps"][0]
        self.assertEqual(set(snap), {"snap", "photo", "width", "height", "people", "garments"})
        self.assertEqual((snap["photo"], snap["width"], snap["height"]), ("photos/12.jpg", 200, 200))
        self.assertEqual(snap["people"], [{"index": 0, "box": [0.0, 0.0, 100.0, 200.0]},
                                          {"index": 1, "box": [100.0, 0.0, 200.0, 200.0]}])
        self.assertEqual([g["garment_id"] for g in snap["garments"]], [f"12-{n}" for n in range(5)])
        self.assertEqual([g["class"] for g in snap["garments"]], ["top", "top", "pants", "top", "skirt"])
        for n, garment in enumerate(snap["garments"]):
            self.assertEqual(set(garment), {"garment_id", "class", "mask", "box"})
            self.assertEqual(garment["mask"], f"masks/12-{n}.png")
            self.assertTrue((self.out / garment["mask"]).is_file())
        self.assertEqual(snap["garments"][0]["box"], [10, 40, 90, 100])
        self.assertEqual((self.out / "photos/12.jpg").read_bytes(), self.photos[0].read_bytes())

    def test_masks_overlay_exactly_the_garment(self):
        self.build()
        with Image.open(self.out / "masks/12-0.png") as handle:
            self.assertEqual(handle.mode, "RGBA")
            alpha = np.asarray(handle)[..., 3]
        expected = np.zeros(SHAPE, dtype=bool)
        expected[40:100, 10:90] = True
        np.testing.assert_array_equal(alpha > 0, expected)

    def test_data_json_holds_no_prediction(self):
        self.build()
        text = (self.out / "data.json").read_text()
        for word in ("status", "share", "reason", "unknown", "duplicate", '"person"', "assigned"):
            self.assertNotIn(word, text)

    def test_predictions_come_from_associate_and_dedupe(self):
        self.build()
        predictions = json.loads((self.out / "predictions.json").read_text())
        self.assertEqual(len(predictions), 10)
        self.assertEqual(set(predictions["12-0"]), {"person", "status", "share"})
        self.assertEqual((predictions["12-0"]["person"], predictions["12-0"]["status"]), (0, "assigned"))
        self.assertEqual((predictions["12-1"]["person"], predictions["12-1"]["status"]), (1, "assigned"))
        self.assertEqual((predictions["12-2"]["person"], predictions["12-2"]["status"]), (0, "assigned"))
        # the weaker top inside the first person's box is labelled too, and flagged duplicate
        self.assertEqual((predictions["12-3"]["person"], predictions["12-3"]["status"]), (0, "duplicate"))
        # a skirt straddling both boxes stays unknown
        self.assertEqual((predictions["12-4"]["person"], predictions["12-4"]["status"]), (None, "unknown"))
        self.assertAlmostEqual(predictions["12-0"]["share"], 1.0)

    def test_no_people_and_no_garments(self):
        self.build(people=[])
        predictions = json.loads((self.out / "predictions.json").read_text())
        self.assertEqual({p["status"] for p in predictions.values()}, {"unknown"})
        self.assertEqual(self.data()["snaps"][0]["people"], [])
        self.build(detections=[])
        self.assertEqual(json.loads((self.out / "predictions.json").read_text()), {})
        self.assertEqual(self.data()["snaps"][0]["garments"], [])

    def test_rebuild_replaces_old_masks_and_photos(self):
        self.build()
        self.build(photos=self.photos[:1])
        self.assertEqual([s["snap"] for s in self.data()["snaps"]], ["12"])
        self.assertFalse((self.out / "photos/5.jpg").exists())

    def test_select_snaps(self):
        subsets = {"12": "multi", "5": "single", "7": "none"}
        picked = outfit_build.select_snaps(self.root / "images", subsets, "multi")
        self.assertEqual([p.parent.name for p in picked], ["12"])
        self.assertEqual([p.parent.name for p in outfit_build.select_snaps(self.root / "images", subsets, "all")], ["5", "12"])
        with self.assertRaises(SystemExit) as caught:
            outfit_build.select_snaps(self.root / "images", {"12": "multi"}, "single")
        self.assertIn("5", str(caught.exception))

    def test_command_line(self):
        args = run.parse_args(run.build_parser(), ["outfit-build"])
        self.assertEqual(args.subset, "multi")
        self.assertEqual(args.out, Path("ml/datasets/embedder-eval-outfit"))
        args = run.parse_args(run.build_parser(), ["outfit-build", "--subset", "single"])
        self.assertEqual(args.out, Path("ml/datasets/embedder-eval-outfit-single"))
        args = run.parse_args(run.build_parser(), ["outfit-build", "--subset", "all", "--out", "x"])
        self.assertEqual(args.out, Path("x"))


if __name__ == "__main__":
    unittest.main()
