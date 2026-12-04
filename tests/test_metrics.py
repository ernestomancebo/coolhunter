"""Regression tests for canonical ModaNet masks and COCOeval matching."""

import unittest

from pycocotools import mask

from coolhunter_vision.metrics import prove, rasterize


class EvaluatorTest(unittest.TestCase):
    def test_zero_source_id_and_disconnected_polygons(self):
        image = {"id": 0, "height": 64, "width": 64}
        first = rasterize(
            {
                "id": 0,
                "image_id": 0,
                "category_id": 1,
                "segmentation": [
                    [2, 2, 12, 2, 12, 12, 2, 12],
                    [30, 2, 40, 2, 40, 12, 30, 12],
                ],
            },
            image,
        )
        second = rasterize(
            {
                "id": 1,
                "image_id": 0,
                "category_id": 2,
                "segmentation": [[20, 40, 50, 40, 50, 60, 20, 60]],
            },
            image,
        )
        decoded = mask.decode(first["segmentation"])
        self.assertEqual(first["id"], 0)
        self.assertEqual(decoded[5, 5], 1)
        self.assertEqual(decoded[5, 35], 1)
        self.assertEqual(decoded[5, 22], 0)

        report = prove(
            {
                "images": [image],
                "annotations": [first, second],
                "categories": [{"id": 1, "name": "top"}, {"id": 2, "name": "pants"}],
            }
        )
        self.assertAlmostEqual(report["copied"]["mask_map50_95"], 1)
        self.assertEqual(report["missing"]["classes"]["pants"]["recall50"], 0)
        self.assertEqual(report["wrong_labels"]["mask_map50_95"], 0)
