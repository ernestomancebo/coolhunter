"""person_masks: COCO segmentation model results turned into box, conf and a full-resolution boolean mask."""

import sys
import unittest
from pathlib import Path

import numpy as np
from coolhunter_core.testing import FakePersonModel, rect_masks

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/outfit_assembly"))
import person_masks as pm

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


if __name__ == "__main__":
    unittest.main()
