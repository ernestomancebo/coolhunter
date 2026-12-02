"""The single-photo matching chain: segment, crop, embed, search the class's catalog rows."""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from embedder_fakes import BoxSegmenter, MeanColourEmbedder, catalog_index, swatch_rows
from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/embedder_eval"))
import pipeline

RED, GREEN, BLUE = (200, 0, 0), (0, 200, 0), (0, 0, 200)


# id, colour, article_type, class, colour name
CATALOG = [
    (1, RED, "Tshirts", "top", "red"),
    (2, (200, 100, 0), "Shirts", "top", "orange"),
    (3, BLUE, "Tshirts", "top", "blue"),
    (4, GREEN, "Jeans", "pants", "green"),
    (5, BLUE, "Jeans", "pants", "blue"),
    (6, GREEN, "Tshirts", "top", "green"),  # looks like the pants query but must never be returned for it
]


class MatcherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.rows = swatch_rows(root, CATALOG)
        self.embedder = MeanColourEmbedder()
        self.index = catalog_index(self.embedder, self.rows)
        self.embedder.calls = 0
        self.photo = root / "photo.png"
        image = np.full((200, 100, 3), 128, dtype=np.uint8)
        image[10:70, 10:70] = RED  # top
        image[80:180, 20:60] = GREEN  # pants
        Image.fromarray(image).save(self.photo)

    def matcher(self, detections):
        segmenter = BoxSegmenter(detections, (200, 100))
        return pipeline.Matcher(segmenter, self.embedder, self.index, self.rows), segmenter

    def test_class_filtered_ranked_items_with_box_and_score(self):
        matcher, _ = self.matcher([(0, 0.9, (10, 70, 10, 70)), (1, 0.8, (80, 180, 20, 60))])
        out = matcher.match(self.photo, k=2)
        self.assertEqual(out["photo"], str(self.photo))
        top, pants = out["garments"]
        self.assertEqual((top["class"], top["box"]), ("top", [10, 10, 70, 70]))
        self.assertAlmostEqual(top["score"], 0.9, places=5)
        self.assertEqual([item["id"] for item in top["items"]], [1, 2])
        self.assertGreater(top["items"][0]["score"], top["items"][1]["score"])
        self.assertEqual(set(top["items"][0]), {"id", "path", "score", "article_type", "colour"})
        self.assertEqual(top["items"][0]["article_type"], "Tshirts")
        self.assertEqual(top["items"][0]["colour"], "red")
        self.assertEqual(top["items"][0]["path"], str(self.rows[0]["path"]))
        # pants search sees pants rows only: the identical-looking green top (id 6) is not eligible
        self.assertEqual((pants["class"], pants["box"]), ("pants", [20, 80, 60, 180]))
        self.assertEqual([item["id"] for item in pants["items"]], [4, 5])

    def test_k_limits_items(self):
        matcher, _ = self.matcher([(0, 0.9, (10, 70, 10, 70))])
        self.assertEqual(len(matcher.match(self.photo, k=1)["garments"][0]["items"]), 1)

    def test_one_garment_per_class_keeps_the_most_confident(self):
        matcher, _ = self.matcher([(0, 0.4, (80, 120, 20, 60)), (0, 0.9, (10, 70, 10, 70))])
        garments = matcher.match(self.photo)["garments"]
        self.assertEqual(len(garments), 1)
        self.assertEqual(garments[0]["box"], [10, 10, 70, 70])
        self.assertAlmostEqual(garments[0]["score"], 0.9, places=5)

    def test_class_without_catalog_rows_is_kept_with_a_note(self):
        matcher, _ = self.matcher([(3, 0.7, (10, 70, 10, 70))])
        garment = matcher.match(self.photo)["garments"][0]
        self.assertEqual(garment["class"], "skirt")
        self.assertEqual(garment["items"], [])
        self.assertIn("skirt", garment["note"])

    def test_unusable_crop_is_kept_with_a_note(self):
        matcher, _ = self.matcher([(2, 0.7, (10, 20, 10, 20)), (0, 0.9, (10, 70, 10, 70))])
        dress, top = matcher.match(self.photo)["garments"][::-1]
        self.assertEqual(dress["class"], "dress")
        self.assertEqual(dress["items"], [])
        self.assertIn("note", dress)
        self.assertEqual(top["class"], "top")
        self.assertTrue(top["items"])
        self.assertNotIn("note", top)

    def test_models_run_once_per_photo(self):
        matcher, segmenter = self.matcher([(0, 0.9, (10, 70, 10, 70)), (1, 0.8, (80, 180, 20, 60))])
        matcher.match(self.photo)
        self.assertEqual(segmenter.calls, 1)
        self.assertEqual(self.embedder.calls, 1)

    def test_photo_without_detections(self):
        matcher, _ = self.matcher([])
        self.assertEqual(matcher.match(self.photo)["garments"], [])
        self.assertEqual(self.embedder.calls, 0)


if __name__ == "__main__":
    unittest.main()
