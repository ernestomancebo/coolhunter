"""Person detection: ultralytics results turned into boxes, or into box, conf and a full-resolution boolean mask."""

import unittest
from pathlib import Path
from types import SimpleNamespace

import coolhunter_core.people as pm
import numpy as np
from coolhunter_core.testing import FakePersonModel, rect_masks

SHAPE = (60, 80)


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
        model = FakeModel({"7": [box(100, 900, 0.8)]}, height=1200)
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
