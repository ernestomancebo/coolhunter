"""Person detection: ultralytics results turned into boxes, or into box, conf and a full-resolution boolean mask."""

import unittest
from pathlib import Path

import coolhunter_core.people as pm
import numpy as np
from coolhunter_core.testing import (
    FakeDetectModel,
    FakePersonModel,
    detect_box,
    rect_masks,
)

SHAPE = (60, 80)


class PersonMasksTest(unittest.TestCase):
    def test_default_weights(self):
        self.assertEqual(pm.DEFAULT_WEIGHTS, "yolo11n-seg.pt")

    def test_boxes_confidences_and_masks(self):
        masks = rect_masks(SHAPE, [(5, 50, 5, 30), (10, 55, 40, 70)])
        model = FakePersonModel(
            [(5, 5, 30, 50, 0.9), (40, 10, 70, 55, 0.6)], SHAPE, masks
        )
        out = pm.person_masks(model, "p.jpg", 0.3)
        self.assertEqual(
            [p["box"] for p in out], [[5.0, 5.0, 30.0, 50.0], [40.0, 10.0, 70.0, 55.0]]
        )
        self.assertEqual([p["conf"] for p in out], [0.9, 0.6])
        for person, expected in zip(out, masks, strict=True):
            self.assertEqual(person["mask"].dtype, bool)
            self.assertEqual(person["mask"].shape, SHAPE)
            np.testing.assert_array_equal(person["mask"], expected)

    def test_asks_for_persons_at_full_resolution(self):
        model = FakePersonModel(
            [(5, 5, 30, 50, 0.9)], SHAPE, rect_masks(SHAPE, [(5, 50, 5, 30)])
        )
        pm.person_masks(model, "p.jpg", 0.4)
        source, kwargs = model.calls[0]
        self.assertEqual(source, "p.jpg")
        self.assertEqual(
            (kwargs["classes"], kwargs["conf"], kwargs["retina_masks"]),
            ([0], 0.4, True),
        )

    def test_nobody_detected(self):
        self.assertEqual(pm.person_masks(FakePersonModel([], SHAPE), "p.jpg"), [])
        self.assertEqual(pm.person_masks(FakePersonModel([], SHAPE, []), "p.jpg"), [])


class DetectTest(unittest.TestCase):
    def test_returns_boxes_and_height_and_asks_for_people_only(self):
        model = FakeDetectModel({"7": [detect_box(100, 900, 0.8)]}, height=1200)
        boxes, height = pm.detect(model, Path("images/7/main.jpg"), conf=0.25)
        self.assertEqual(height, 1200)
        self.assertEqual(len(boxes), 1)
        self.assertAlmostEqual(boxes[0]["conf"], 0.8, places=5)
        self.assertEqual(boxes[0]["xyxy"], [10.0, 100.0, 50.0, 900.0])
        kwargs = model.calls[0][1]
        self.assertEqual(kwargs["classes"], [0])
        self.assertEqual(kwargs["conf"], 0.25)


if __name__ == "__main__":
    unittest.main()
