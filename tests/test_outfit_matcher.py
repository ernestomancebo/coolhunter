"""OutfitMatcher: the matched garments grouped by person, uncertain ones left unassigned."""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import mock

import numpy as np
from embedder_fakes import BoxSegmenter, MeanColourEmbedder, catalog_index, swatch_rows
from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/embedder_eval"))
import pipeline
import run

RED, GREEN, BLUE = (200, 0, 0), (0, 200, 0), (0, 0, 200)
CATALOG = [
    (1, RED, "Tshirts", "top", "red"),
    (2, BLUE, "Tshirts", "top", "blue"),
    (3, GREEN, "Jeans", "pants", "green"),
    (4, BLUE, "Jeans", "pants", "blue"),
    (5, (200, 100, 0), "Skirts", "skirt", "orange"),
]
SHAPE = (200, 200)


class FakePersonModel:
    """Detection model returning fixed person boxes (x1, y1, x2, y2, conf) and recording its calls."""

    def __init__(self, boxes):
        self.boxes = boxes
        self.calls = []

    def predict(self, source, **kwargs):
        self.calls.append((source, kwargs))
        xyxy = np.array([b[:4] for b in self.boxes], dtype=float).reshape(-1, 4)
        conf = np.array([b[4] for b in self.boxes], dtype=float)
        return [SimpleNamespace(boxes=SimpleNamespace(xyxy=xyxy, conf=conf), orig_shape=SHAPE)]


class OutfitMatcherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.rows = swatch_rows(root, CATALOG)
        self.embedder = MeanColourEmbedder()
        self.index = catalog_index(self.embedder, self.rows)
        self.photo = root / "photo.png"
        image = np.full((*SHAPE, 3), 128, dtype=np.uint8)
        image[40:100, 10:90] = RED  # left person's top
        image[40:100, 110:190] = BLUE  # right person's top
        image[120:190, 20:80] = GREEN  # left person's pants
        image[120:190, 120:180] = BLUE  # right person's pants
        Image.fromarray(image).save(self.photo)
        self.people = [(0, 0, 100, 200, 0.9), (100, 0, 200, 200, 0.8)]

    def outfit(self, detections, people=None, conf=0.3):
        segmenter = BoxSegmenter(detections, SHAPE)
        matcher = pipeline.Matcher.single(segmenter, self.embedder, self.index, self.rows)
        model = FakePersonModel(self.people if people is None else people)
        return pipeline.OutfitMatcher(matcher, model, conf), matcher, model

    def two_person_detections(self):
        return [(0, 0.9, (40, 100, 10, 90)), (0, 0.8, (40, 100, 110, 190)),
                (1, 0.7, (120, 190, 20, 80)), (1, 0.6, (120, 190, 120, 180))]

    def test_two_people_each_get_their_own_top(self):
        outfit, _, model = self.outfit(self.two_person_detections())
        out = outfit.match(self.photo, k=2)
        self.assertEqual(out["photo"], str(self.photo))
        self.assertEqual(out["unassigned"], [])
        self.assertEqual(out["notes"], [])
        self.assertEqual([p["person"]["index"] for p in out["people"]], [0, 1])
        self.assertEqual(out["people"][0]["person"]["box"], [0.0, 0.0, 100.0, 200.0])
        self.assertAlmostEqual(out["people"][1]["person"]["score"], 0.8)
        left, right = out["people"][0]["garments"], out["people"][1]["garments"]
        self.assertEqual([g["class"] for g in left], ["top", "pants"])
        self.assertEqual([g["class"] for g in right], ["top", "pants"])
        self.assertEqual(left[0]["items"][0]["id"], 1)  # red top
        self.assertEqual(right[0]["items"][0]["id"], 2)  # blue top
        self.assertEqual(left[1]["items"][0]["id"], 3)  # green pants
        self.assertEqual(right[1]["items"][0]["id"], 4)  # blue pants
        self.assertEqual(left[0]["region"], "upper")
        self.assertEqual(left[1]["region"], "lower")
        self.assertEqual(left[0]["association"]["status"], "assigned")
        self.assertEqual(left[0]["association"]["person"], 0)
        self.assertEqual(set(left[0]["association"]), {"status", "person", "share", "reason"})
        self.assertEqual(model.calls[0][1]["conf"], 0.3)

    def test_ambiguous_garment_goes_to_unassigned(self):
        # a skirt straddling both people (half in each box) is unknown, not forced onto one of them
        detections = [(0, 0.9, (40, 100, 10, 90)), (3, 0.8, (130, 180, 60, 140))]
        out = self.outfit(detections)[0].match(self.photo)
        self.assertEqual([g["class"] for g in out["people"][0]["garments"]], ["top"])
        self.assertEqual(out["people"][1]["garments"], [])  # a person with no garment is still listed
        (skirt,) = out["unassigned"]
        self.assertEqual((skirt["class"], skirt["association"]["status"]), ("skirt", "unknown"))
        self.assertIsNone(skirt["association"]["person"])
        self.assertEqual(skirt["region"], "lower")
        self.assertIn("items", skirt)

    def test_duplicate_keeps_items_and_the_person_index(self):
        detections = [(0, 0.9, (40, 100, 10, 90)), (0, 0.5, (45, 95, 15, 85))]
        out = self.outfit(detections)[0].match(self.photo, k=1)
        self.assertEqual(len(out["people"][0]["garments"]), 1)
        (dup,) = out["unassigned"]
        self.assertEqual((dup["association"]["status"], dup["association"]["person"]), ("duplicate", 0))
        self.assertEqual(len(dup["items"]), 1)

    def test_every_instance_is_searched_but_plain_match_keeps_one_per_class(self):
        detections = self.two_person_detections()
        outfit, matcher, _ = self.outfit(detections)
        outfit_out = outfit.match(self.photo)
        self.assertEqual(sum(len(p["garments"]) for p in outfit_out["people"]), 4)
        plain = matcher.match(self.photo)
        self.assertEqual(set(plain), {"photo", "garments"})
        self.assertEqual([g["class"] for g in plain["garments"]], ["top", "pants"])
        self.assertAlmostEqual(plain["garments"][0]["score"], 0.9, places=5)
        self.assertAlmostEqual(plain["garments"][1]["score"], 0.7, places=5)
        for garment in plain["garments"]:
            self.assertNotIn("association", garment)
            self.assertNotIn("region", garment)

    def test_no_people(self):
        out = self.outfit(self.two_person_detections(), people=[])[0].match(self.photo)
        self.assertEqual(out["people"], [])
        self.assertEqual(len(out["unassigned"]), 4)
        self.assertTrue(all(g["association"]["status"] == "unknown" for g in out["unassigned"]))
        self.assertEqual(len(out["notes"]), 1)
        self.assertIn("no person", out["notes"][0])

    def test_no_garments(self):
        out = self.outfit([])[0].match(self.photo)
        self.assertEqual([p["garments"] for p in out["people"]], [[], []])
        self.assertEqual(out["unassigned"], [])

    def test_json_serialisable(self):
        outfit, _, _ = self.outfit(self.two_person_detections())
        out = outfit.match(self.photo)
        self.assertEqual(json.loads(json.dumps(out)), out)


class OutfitCommandTest(unittest.TestCase):
    def test_outfit_flag_prints_the_outfit_and_plain_match_is_untouched(self):
        result = {"photo": "p.jpg", "people": [], "unassigned": [], "notes": ["no person detected"]}
        with TemporaryDirectory() as tmp:
            photo, weights = Path(tmp) / "p.jpg", Path(tmp) / "w.pt"
            photo.write_bytes(b"x")
            weights.write_bytes(b"x")
            outfit = mock.Mock()
            outfit.match.return_value = result
            out = io.StringIO()
            with mock.patch("pipeline.OutfitMatcher.from_paths", return_value=outfit) as from_paths, \
                    mock.patch("pipeline.Matcher.from_paths") as plain, contextlib.redirect_stdout(out):
                run.main(["match", "--photo", str(photo), "--k", "3", "--segmenter", str(weights), "--outfit"])
        self.assertEqual(json.loads(out.getvalue()), result)
        outfit.match.assert_called_once_with(photo, 3)
        plain.assert_not_called()
        self.assertEqual(from_paths.call_args.args[4], "yolo11n.pt")

    def test_flag_defaults_off(self):
        with TemporaryDirectory() as tmp:
            photo = Path(tmp) / "p.jpg"
            photo.write_bytes(b"x")
            args = run.build_parser().parse_args(["match", "--photo", str(photo)])
        self.assertFalse(args.outfit)


if __name__ == "__main__":
    unittest.main()
