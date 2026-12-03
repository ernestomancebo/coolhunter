"""outfit-build: photos, masks, the page's data.json (no predictions in it) and predictions.json from fake models."""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from embedder_fakes import BoxSegmenter, FakePersonModel, rect_masks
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

    def build(self, detections=DETECTIONS, people=PEOPLE, photos=None, **options):
        segmenter = BoxSegmenter(detections, SHAPE)
        persons = FakePersonModel(
            people, SHAPE, rect_masks(SHAPE, [(int(y1), int(y2), int(x1), int(x2)) for x1, y1, x2, y2, _ in people]))
        count = outfit_build.build(self.photos if photos is None else photos, segmenter, persons, self.out, **options)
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
        self.assertEqual(snap["people"], [{"index": 0, "box": [0.0, 0.0, 100.0, 200.0], "mask": "masks/12-person0.png"},
                                          {"index": 1, "box": [100.0, 0.0, 200.0, 200.0], "mask": "masks/12-person1.png"}])
        # the skirt spans both people: it is labelled as one piece per person, never as the whole mask
        ids = ["12-0", "12-1", "12-2", "12-3", "12-4-p0", "12-4-p1"]
        self.assertEqual([g["garment_id"] for g in snap["garments"]], ids)
        self.assertEqual([g["class"] for g in snap["garments"]], ["top", "top", "pants", "top", "skirt", "skirt"])
        for garment in snap["garments"]:
            self.assertEqual(set(garment), {"garment_id", "class", "mask", "box"})
            self.assertEqual(garment["mask"], f"masks/{garment['garment_id']}.png")
            self.assertTrue((self.out / garment["mask"]).is_file())
        self.assertEqual(snap["garments"][4]["box"], [60, 130, 100, 180])
        self.assertEqual(snap["garments"][5]["box"], [100, 130, 140, 180])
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

    def test_person_masks_are_written_white_at_photo_resolution(self):
        self.build()
        with Image.open(self.out / "masks/12-person1.png") as handle:
            self.assertEqual((handle.mode, handle.size), ("RGBA", (200, 200)))
            pixels = np.asarray(handle)
        expected = np.zeros(SHAPE, dtype=bool)
        expected[0:200, 100:200] = True
        np.testing.assert_array_equal(pixels[..., 3] > 0, expected)
        self.assertTrue((pixels[expected][:, :3] == 255).all())

    def test_split_pieces_are_masked_to_their_person(self):
        self.build()
        with Image.open(self.out / "masks/12-4-p0.png") as handle:
            alpha = np.asarray(handle)[..., 3]
        expected = np.zeros(SHAPE, dtype=bool)
        expected[130:180, 60:100] = True
        np.testing.assert_array_equal(alpha > 0, expected)

    def test_data_json_holds_no_prediction(self):
        self.build()
        text = (self.out / "data.json").read_text()
        for word in ("status", "share", "reason", "unknown", "duplicate", '"person"', "assigned", "split_from"):
            self.assertNotIn(word, text)

    def test_predictions_come_from_associate_and_dedupe(self):
        self.build()
        predictions = json.loads((self.out / "predictions.json").read_text())
        self.assertEqual(len(predictions), 12)
        self.assertEqual(set(predictions["12-0"]), {"person", "status", "share", "split_from"})
        self.assertEqual((predictions["12-0"]["person"], predictions["12-0"]["status"]), (0, "assigned"))
        self.assertEqual((predictions["12-1"]["person"], predictions["12-1"]["status"]), (1, "assigned"))
        self.assertEqual((predictions["12-2"]["person"], predictions["12-2"]["status"]), (0, "assigned"))
        # the weaker top inside the first person's mask is labelled too, and flagged duplicate
        self.assertEqual((predictions["12-3"]["person"], predictions["12-3"]["status"]), (0, "duplicate"))
        self.assertIsNone(predictions["12-0"]["split_from"])
        # the skirt spanning both people is split into one assigned piece per person
        self.assertNotIn("12-4", predictions)
        self.assertEqual([(predictions[f"12-4-p{n}"]["person"], predictions[f"12-4-p{n}"]["status"],
                           predictions[f"12-4-p{n}"]["split_from"]) for n in (0, 1)],
                         [(0, "assigned", "12-4"), (1, "assigned", "12-4")])
        self.assertAlmostEqual(predictions["12-0"]["share"], 1.0)

    def test_paired_instances_are_labelled_individually_and_not_flagged(self):
        shoes = [(4, 0.9, (165, 199, 10, 45)), (4, 0.6, (165, 199, 50, 85))]
        self.build(detections=shoes)
        snap = self.data()["snaps"][0]
        self.assertEqual([g["garment_id"] for g in snap["garments"]], ["12-0", "12-1"])
        predictions = json.loads((self.out / "predictions.json").read_text())
        self.assertEqual([predictions[g]["status"] for g in ("12-0", "12-1")], ["assigned", "assigned"])

    def test_refuses_to_overwrite_labels_unless_forced(self):
        self.build()
        (self.out / "assignments.json").write_text('{"12-0": 0}')
        with self.assertRaises(SystemExit) as caught:
            self.build()
        self.assertIn("assignments.json", str(caught.exception))
        self.assertIn("move", str(caught.exception))
        self.assertEqual((self.out / "assignments.json").read_text(), '{"12-0": 0}')
        self.assertEqual(self.build(force=True)[0], 2)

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

    def test_command_refuses_before_loading_models(self):
        self.out.mkdir()
        (self.out / "assignments.json").write_text("{}")
        weights = self.root / "w.pt"
        weights.write_bytes(b"x")
        with self.assertRaises(SystemExit) as caught:
            run.main(["outfit-build", "--subset", "all", "--out", str(self.out), "--segmenter", str(weights),
                      "--photos-dir", str(self.root / "images")])
        self.assertIn("assignments.json", str(caught.exception))
        self.assertFalse((self.out / "data.json").exists())

    def test_command_line(self):
        args = run.parse_args(run.build_parser(), ["outfit-build"])
        self.assertEqual(args.subset, "multi")
        self.assertEqual(args.out, Path("ml/datasets/embedder-eval-outfit"))
        args = run.parse_args(run.build_parser(), ["outfit-build", "--subset", "single"])
        self.assertEqual(args.out, Path("ml/datasets/embedder-eval-outfit-single"))
        args = run.parse_args(run.build_parser(), ["outfit-build", "--subset", "all", "--out", "x"])
        self.assertEqual(args.out, Path("x"))
        self.assertFalse(args.force)
        self.assertEqual(args.person_weights, "yolo11n-seg.pt")
        self.assertTrue(run.parse_args(run.build_parser(), ["outfit-build", "--force"]).force)


if __name__ == "__main__":
    unittest.main()
