"""OutfitFinder: the catalog-free half of the outfit matcher."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from coolhunter_core.garments import OutfitFinder, group_paired, mask_box
from coolhunter_core.testing import (
    BoxSegmenter,
    CropSegmenter,
    FakePersonModel,
    rect_masks,
)
from PIL import Image

GOLDEN = Path(__file__).with_name("outfit_golden_whole.json")


SHAPE = (200, 200)
RED, BLUE, GREEN = (200, 0, 0), (0, 0, 200), (0, 200, 0)


class OutfitFinderTest(unittest.TestCase):
    """Same photo, people and detections as OutfitMatcherTest, without a catalog."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.photo = Path(self.tmp.name) / "photo.png"
        image = np.full((*SHAPE, 3), 128, dtype=np.uint8)
        image[40:100, 10:90] = RED
        image[40:100, 110:190] = BLUE
        image[120:190, 20:80] = GREEN
        image[120:190, 120:180] = BLUE
        Image.fromarray(image).save(self.photo)
        self.people = [(0, 0, 100, 200, 0.9), (100, 0, 200, 200, 0.8)]

    def two_person_detections(self):
        return [
            (0, 0.9, (40, 100, 10, 90)),
            (0, 0.8, (40, 100, 110, 190)),
            (1, 0.7, (120, 190, 20, 80)),
            (1, 0.6, (120, 190, 120, 180)),
        ]

    def finder(self, detections, people=None, masks=None):
        people = self.people if people is None else people
        if masks is None:
            masks = rect_masks(
                SHAPE,
                [(int(y1), int(y2), int(x1), int(x2)) for x1, y1, x2, y2, _ in people],
            )
        return OutfitFinder(
            BoxSegmenter(detections, SHAPE),
            FakePersonModel(people, SHAPE, masks),
        )

    def test_whole_strategy_matches_the_golden(self):
        detections = self.two_person_detections() + [
            (0, 0.5, (45, 95, 15, 85)),
            (4, 0.6, (165, 199, 50, 85)),
        ]
        found = self.finder(detections).find(self.photo)
        golden = json.loads(GOLDEN.read_text())
        shown = [g for p in golden["people"] for g in p["garments"]] + golden[
            "unassigned"
        ]
        shown.sort(key=lambda g: g["id"])
        got = sorted(found["garments"], key=lambda g: g["id"])
        for key in ("id", "class", "box", "association", "region", "instances"):
            self.assertEqual([g.get(key) for g in got], [g.get(key) for g in shown])
        self.assertEqual(found["notes"], golden["notes"])
        self.assertEqual(
            [p["index"] for p in found["people"]],
            [p["person"]["index"] for p in golden["people"]],
        )

    def test_find_accepts_a_pil_image_and_a_path_alike(self):
        image = Image.open(self.photo).convert("RGB")
        # person_first segments each person's padded crop (x 0..110 and 90..200), whole segments the full photo
        crop_pair = [
            [(0, 0.9, (40, 100, 10, 90))],
            [(0, 0.8, (40, 100, 20, 100))],
        ]
        cases = {
            "whole": lambda: BoxSegmenter(self.two_person_detections(), SHAPE),
            "person_first": lambda: CropSegmenter(crop_pair * 2, SHAPE),
        }
        for strategy, segmenter in cases.items():
            with self.subTest(strategy=strategy):
                masks = rect_masks(SHAPE, [(0, 200, 0, 100), (0, 200, 100, 200)])
                person_model = FakePersonModel(self.people, SHAPE, masks)
                finder = OutfitFinder(segmenter(), person_model, strategy=strategy)
                by_path = finder.find(self.photo)
                by_image = finder.find(image)
                self.assertIs(person_model.calls[-1][0], image)
                self.assertTrue(by_path["garments"])
                self.assertEqual(by_path["notes"], by_image["notes"])
                self.assertEqual(len(by_path["people"]), len(by_image["people"]))
                for a, b in zip(by_path["people"], by_image["people"], strict=True):
                    for key in ("index", "box", "score"):
                        self.assertEqual(a[key], b[key])
                    np.testing.assert_array_equal(a["mask"], b["mask"])
                self.assertEqual(len(by_path["garments"]), len(by_image["garments"]))
                for a, b in zip(by_path["garments"], by_image["garments"], strict=True):
                    for key in ("id", "class", "score", "box", "region", "association"):
                        self.assertEqual(a[key], b[key])
                    np.testing.assert_array_equal(a["mask"], b["mask"])
                    self.assertEqual(
                        a["crop"] and a["crop"].size, b["crop"] and b["crop"].size
                    )

    def test_crop_is_a_pil_image_or_none_when_too_small(self):
        detections = [(0, 0.9, (40, 100, 10, 90)), (1, 0.8, (120, 125, 20, 25))]
        found = self.finder(detections).find(self.photo)
        top, tiny = found["garments"]
        self.assertIsInstance(top["crop"], Image.Image)
        self.assertIsNone(tiny["crop"])

    def test_a_person_without_garments_is_listed_and_no_person_is_noted(self):
        found = self.finder([]).find(self.photo)
        self.assertEqual(len(found["people"]), 2)
        self.assertEqual(found["garments"], [])
        none = self.finder(self.two_person_detections(), people=[]).find(self.photo)
        self.assertEqual(none["people"], [])
        self.assertIn("no person", none["notes"][0])
        self.assertEqual(len(none["garments"]), 4)

    def test_helpers_are_reexported_by_the_matcher(self):
        import coolhunter_core.matcher as core_matcher

        self.assertIs(core_matcher.mask_box, mask_box)
        self.assertEqual(core_matcher.OutfitMatcher.group_paired([]), group_paired([]))

    def test_importing_garments_loads_no_catalog_code(self):
        code = (
            "import sys, coolhunter_core.garments; "
            "assert 'coolhunter_core.index' not in sys.modules "
            "and 'faiss' not in sys.modules "
            "and 'coolhunter_core.catalog' not in sys.modules"
        )
        subprocess.run([sys.executable, "-c", code], check=True)
