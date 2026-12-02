"""The single-photo matching chain: segment, crop, embed, search the class's catalog rows."""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import ClassVar

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/embedder_eval"))
import faiss
import index as idx  # noqa: F401  (sets the OpenMP environment before faiss and torch load)
import pipeline

RED, GREEN, BLUE = (200, 0, 0), (0, 200, 0), (0, 0, 200)


class Tensorish:
    def __init__(self, array):
        self.array = np.asarray(array)

    def cpu(self):
        return self

    def numpy(self):
        return self.array


class FakeSegmenter:
    names: ClassVar = {0: "top", 1: "pants", 2: "dress", 3: "skirt"}

    def __init__(self, detections, shape):
        self.detections = detections  # (class id, score, (top, bottom, left, right))
        self.shape = shape
        self.calls = 0

    def predict(self, source, **kwargs):
        self.calls += 1
        masks = np.zeros((len(self.detections), *self.shape), dtype=np.float32)
        for n, (_, _, (top, bottom, left, right)) in enumerate(self.detections):
            masks[n, top:bottom, left:right] = 1.0
        boxes = SimpleNamespace(
            cls=Tensorish([d[0] for d in self.detections]), conf=Tensorish([d[1] for d in self.detections])
        )
        return [SimpleNamespace(masks=SimpleNamespace(data=Tensorish(masks)), boxes=boxes)]


class MeanColourEmbedder:
    name = "meancolour"

    def __init__(self):
        self.calls = 0

    def embed(self, images):
        self.calls += 1
        vectors = np.stack([np.asarray(im.convert("RGB"), dtype=np.float32).mean(axis=(0, 1)) + 1e-3 for im in images])
        return (vectors / np.linalg.norm(vectors, axis=1, keepdims=True)).astype(np.float32)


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
        self.rows = []
        for pid, colour, kind, our_class, name in CATALOG:
            path = root / f"{pid}.png"
            Image.new("RGB", (40, 50), colour).save(path)
            self.rows.append({"id": pid, "path": path, "article_type": kind, "our_class": our_class, "colour": name})
        self.embedder = MeanColourEmbedder()
        vectors = self.embedder.embed([Image.open(r["path"]) for r in self.rows])
        self.embedder.calls = 0
        self.index = faiss.IndexFlatIP(vectors.shape[1])
        self.index.add(np.ascontiguousarray(vectors))
        self.photo = root / "photo.png"
        image = np.full((200, 100, 3), 128, dtype=np.uint8)
        image[10:70, 10:70] = RED  # top
        image[80:180, 20:60] = GREEN  # pants
        Image.fromarray(image).save(self.photo)

    def matcher(self, detections):
        segmenter = FakeSegmenter(detections, (200, 100))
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
