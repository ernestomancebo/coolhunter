"""The single-photo matching chain: segment, crop, embed, search the class's catalog rows."""

import sys
import types
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import numpy as np
from coolhunter_core.testing import (
    BoxSegmenter,
    MeanColourEmbedder,
    catalog_index,
    swatch_rows,
)
from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/embedder_eval"))
import pipeline
from coolhunter_core import fusion

RED, GREEN, BLUE = (200, 0, 0), (0, 200, 0), (0, 0, 200)


# id, colour, article_type, class, colour name
CATALOG = [
    (1, RED, "Tshirts", "top", "red"),
    (2, (200, 100, 0), "Shirts", "top", "orange"),
    (3, BLUE, "Tshirts", "top", "blue"),
    (4, GREEN, "Jeans", "pants", "green"),
    (5, BLUE, "Jeans", "pants", "blue"),
    (
        6,
        GREEN,
        "Tshirts",
        "top",
        "green",
    ),  # looks like the pants query but must never be returned for it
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
        return pipeline.Matcher.single(
            segmenter, self.embedder, self.index, self.rows
        ), segmenter

    def test_class_filtered_ranked_items_with_box_and_score(self):
        matcher, _ = self.matcher(
            [(0, 0.9, (10, 70, 10, 70)), (1, 0.8, (80, 180, 20, 60))]
        )
        out = matcher.match(self.photo, k=2)
        self.assertEqual(out["photo"], str(self.photo))
        top, pants = out["garments"]
        self.assertEqual((top["class"], top["box"]), ("top", [10, 10, 70, 70]))
        self.assertAlmostEqual(top["score"], 0.9, places=5)
        self.assertEqual([item["id"] for item in top["items"]], [1, 2])
        self.assertGreater(top["items"][0]["score"], top["items"][1]["score"])
        self.assertEqual(
            set(top["items"][0]), {"id", "path", "score", "article_type", "colour"}
        )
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
        matcher, _ = self.matcher(
            [(0, 0.4, (80, 120, 20, 60)), (0, 0.9, (10, 70, 10, 70))]
        )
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
        matcher, _ = self.matcher(
            [(2, 0.7, (10, 20, 10, 20)), (0, 0.9, (10, 70, 10, 70))]
        )
        dress, top = matcher.match(self.photo)["garments"][::-1]
        self.assertEqual(dress["class"], "dress")
        self.assertEqual(dress["items"], [])
        self.assertIn("note", dress)
        self.assertEqual(top["class"], "top")
        self.assertTrue(top["items"])
        self.assertNotIn("note", top)

    def test_models_run_once_per_photo(self):
        matcher, segmenter = self.matcher(
            [(0, 0.9, (10, 70, 10, 70)), (1, 0.8, (80, 180, 20, 60))]
        )
        matcher.match(self.photo)
        self.assertEqual(segmenter.calls, 1)
        self.assertEqual(self.embedder.calls, 1)

    def test_photo_without_detections(self):
        matcher, _ = self.matcher([])
        self.assertEqual(matcher.match(self.photo)["garments"], [])
        self.assertEqual(self.embedder.calls, 0)


class RrfMatcherTest(unittest.TestCase):
    """The same catalog and photo as MatcherTest, searched by the fusion of two embedders that rank differently."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.rows = swatch_rows(root, CATALOG)
        self.dino = MeanColourEmbedder("dinov2")
        self.clip = MeanColourEmbedder("fashionclip", power=3.0)
        self.indexes = {
            "dinov2": catalog_index(self.dino, self.rows),
            "fashionclip": catalog_index(self.clip, self.rows),
        }
        self.dino.calls = self.clip.calls = 0
        self.photo = root / "photo.png"
        image = np.full((200, 100, 3), 128, dtype=np.uint8)
        image[10:70, 10:70] = (200, 60, 0)  # a top between red and orange
        image[80:180, 20:60] = GREEN  # pants
        Image.fromarray(image).save(self.photo)

    def matcher(self, detections, depth=fusion.DEPTH):
        segmenter = BoxSegmenter(detections, (200, 100))
        embedders = {"dinov2": self.dino, "fashionclip": self.clip}
        return pipeline.Matcher.rrf(
            segmenter, embedders, self.indexes, self.rows, depth=depth
        ), segmenter

    def single(self, embedder, detections):
        index = self.indexes[embedder.name]
        segmenter = BoxSegmenter(detections, (200, 100))
        return pipeline.Matcher.single(segmenter, embedder, index, self.rows)

    def test_fused_order_scores_and_ranks(self):
        detections = [(0, 0.9, (10, 70, 10, 70))]
        matcher, _ = self.matcher(detections)
        top = matcher.match(self.photo, k=4)["garments"][0]
        ranked = {
            name: [
                item["id"]
                for item in self.single(embedder, detections).match(self.photo, k=50)[
                    "garments"
                ][0]["items"]
            ]
            for name, embedder in (("dinov2", self.dino), ("fashionclip", self.clip))
        }
        self.assertNotEqual(
            ranked["dinov2"], ranked["fashionclip"]
        )  # the fakes must disagree for this to mean anything
        for item in top["items"]:
            self.assertEqual(
                set(item), {"id", "path", "score", "article_type", "colour", "ranks"}
            )
            ranks = {name: ids.index(item["id"]) + 1 for name, ids in ranked.items()}
            self.assertEqual(item["ranks"], ranks)
            self.assertAlmostEqual(
                item["score"], sum(1 / (60 + r) for r in ranks.values()), places=9
            )
        scores = [item["score"] for item in top["items"]]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertEqual(sorted(item["id"] for item in top["items"]), [1, 2, 3, 6])
        self.assertAlmostEqual(
            top["score"], 0.9, places=5
        )  # the garment's own score is still the segmenter's

    def test_class_filter_and_k_apply(self):
        matcher, _ = self.matcher(
            [(0, 0.9, (10, 70, 10, 70)), (1, 0.8, (80, 180, 20, 60))]
        )
        top, pants = matcher.match(self.photo, k=2)["garments"]
        self.assertEqual(len(top["items"]), 2)
        self.assertEqual(sorted(item["id"] for item in pants["items"]), [4, 5])
        self.assertEqual(pants["items"][0]["id"], 4)  # the green pants

    def test_a_row_outside_one_models_depth_has_a_null_rank(self):
        matcher, _ = self.matcher([(0, 0.9, (10, 70, 10, 70))], depth=1)
        items = matcher.match(self.photo, k=5)["garments"][0]["items"]
        for item in items:
            self.assertIn(None, item["ranks"].values())
            self.assertEqual(set(item["ranks"]), {"dinov2", "fashionclip"})

    def test_notes_survive_for_unusable_crops_and_classes_without_rows(self):
        matcher, _ = self.matcher(
            [
                (3, 0.7, (10, 70, 10, 70)),
                (2, 0.7, (80, 90, 10, 20)),
                (0, 0.9, (10, 70, 10, 70)),
            ]
        )
        garments = {g["class"]: g for g in matcher.match(self.photo)["garments"]}
        self.assertEqual(garments["skirt"]["items"], [])
        self.assertIn("skirt", garments["skirt"]["note"])
        self.assertEqual(garments["dress"]["items"], [])
        self.assertIn("note", garments["dress"])
        self.assertTrue(garments["top"]["items"])
        self.assertNotIn("note", garments["top"])

    def test_each_model_runs_once_per_photo(self):
        matcher, segmenter = self.matcher(
            [(0, 0.9, (10, 70, 10, 70)), (1, 0.8, (80, 180, 20, 60))]
        )
        matcher.match(self.photo)
        self.assertEqual((segmenter.calls, self.dino.calls, self.clip.calls), (1, 1, 1))

    def test_photo_without_detections(self):
        matcher, _ = self.matcher([])
        self.assertEqual(matcher.match(self.photo)["garments"], [])
        self.assertEqual((self.dino.calls, self.clip.calls), (0, 0))


class FromPathsTest(unittest.TestCase):
    """from_paths wiring, with every loader replaced by a fake: no real model or catalog is touched."""

    def load(self, name):
        rows = [
            {
                "id": 1,
                "our_class": "top",
                "path": "x",
                "article_type": "t",
                "colour": "c",
            }
        ]
        loaded, built = [], []
        fake_embedders = types.SimpleNamespace(
            load_embedder=lambda n, device: loaded.append(n) or MeanColourEmbedder(n)
        )
        fake_yolo = types.SimpleNamespace(YOLO=lambda path: BoxSegmenter([], (10, 10)))
        with (
            mock.patch.dict(
                sys.modules,
                {"coolhunter_core.embedders": fake_embedders, "ultralytics": fake_yolo},
            ),
            mock.patch.object(pipeline, "cached_catalog", return_value=(rows, {})),
            mock.patch(
                "coolhunter_core.index.build_index",
                side_effect=lambda e, r, c, verbose=False: (
                    built.append(e.name) or "index"
                ),
            ),
        ):
            matcher = pipeline.Matcher.from_paths("w.pt", name, "cache", "root")
        return matcher, loaded, built

    def test_rrf_loads_and_indexes_both_models(self):
        matcher, loaded, built = self.load("rrf")
        self.assertEqual(
            (loaded, built), (["dinov2", "fashionclip"], ["dinov2", "fashionclip"])
        )
        self.assertIsInstance(matcher.retriever, pipeline.RrfRetriever)

    def test_a_single_name_loads_one_model(self):
        matcher, loaded, built = self.load("openclip")
        self.assertEqual((loaded, built), (["openclip"], ["openclip"]))
        self.assertIsInstance(matcher.retriever, pipeline.SingleRetriever)


if __name__ == "__main__":
    unittest.main()
