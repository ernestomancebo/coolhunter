"""Query crops: masked/rect crops, ModaNet ground-truth queries and segmenter queries."""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import torch
from coolhunter_core.testing import FakeModel, FakeResult
from PIL import Image
from pycocotools import mask as mask_utils

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/embedder_eval"))
import queries

CLASSES = {
    "bag",
    "belt",
    "footwear",
    "outer",
    "dress",
    "sunglasses",
    "pants",
    "top",
    "shorts",
    "skirt",
    "headwear",
    "scarf/tie",
}


def square_mask(h=100, w=100, top=30, left=30, size=40):
    mask = np.zeros((h, w), dtype=bool)
    mask[top : top + size, left : left + size] = True
    return mask


def gradient_image(h=100, w=100):
    array = np.zeros((h, w, 3), dtype=np.uint8)
    array[..., 0] = np.arange(w)[None, :]
    array[..., 1] = np.arange(h)[:, None]
    array[..., 2] = 7
    return Image.fromarray(array)


class CropTest(unittest.TestCase):
    def test_masked_fills_outside_mask(self):
        image = gradient_image()
        mask = square_mask()
        # a hole inside the box, so the fill has to show up inside the padded box
        mask[40:50, 40:50] = False
        out = queries.crop(image, mask, "masked", pad=0.05, fill=(1, 2, 3))
        self.assertEqual(out.size, (44, 44))  # 40 + 2 * 2 px of padding
        pixels = np.asarray(out)
        self.assertEqual(tuple(pixels[0, 0]), (1, 2, 3))
        self.assertEqual(tuple(pixels[12, 12]), (1, 2, 3))  # inside the hole
        self.assertEqual(
            tuple(pixels[2, 2]), tuple(np.asarray(image)[30, 30])
        )  # inside the mask

    def test_rect_keeps_original_pixels(self):
        image = gradient_image()
        out = queries.crop(image, square_mask(), "rect", pad=0.05)
        self.assertEqual(out.size, (44, 44))
        np.testing.assert_array_equal(np.asarray(out), np.asarray(image)[28:72, 28:72])

    def test_padding_is_clamped_to_the_image(self):
        out = queries.crop(
            gradient_image(), square_mask(top=0, left=0, size=40), "rect", pad=0.5
        )
        self.assertEqual(out.size, (60, 60))

    def test_none_for_empty_or_tiny_mask(self):
        image = gradient_image()
        self.assertIsNone(
            queries.crop(image, np.zeros((100, 100), dtype=bool), "masked")
        )
        self.assertIsNone(queries.crop(image, square_mask(size=10), "rect"))
        self.assertIsNotNone(
            queries.crop(image, square_mask(size=10), "rect", min_side=10)
        )

    def test_bad_style_and_bad_mask_shape(self):
        with self.assertRaises(ValueError):
            queries.crop(gradient_image(), square_mask(), "circle")
        with self.assertRaises(ValueError):
            queries.crop(gradient_image(), np.ones((50, 50), dtype=bool), "rect")

    def test_converts_to_rgb(self):
        out = queries.crop(gradient_image().convert("L"), square_mask(), "rect")
        self.assertEqual(out.mode, "RGB")


def rle(mask):
    encoded = mask_utils.encode(np.asfortranarray(mask.astype(np.uint8)))
    return {"size": list(mask.shape), "counts": encoded["counts"].decode()}


def write_truth(root):
    names = ["bag", "footwear", "top", "umbrella"]
    categories = [{"id": i + 1, "name": n} for i, n in enumerate(names)]
    images, annotations = [], []
    for image_id in range(1, 11):
        images.append(
            {
                "id": image_id,
                "file_name": f"images/val/{image_id}.jpg",
                "width": 20,
                "height": 10,
            }
        )
    ann_id = 0
    for image_id in range(1, 11):
        for category_id in (1, 2, 4):
            ann_id += 1
            mask = np.zeros((10, 20), dtype=bool)
            mask[2:6, 3:9] = True
            annotations.append(
                {
                    "id": ann_id,
                    "image_id": image_id,
                    "category_id": category_id,
                    "iscrowd": 0,
                    "segmentation": rle(mask),
                }
            )
    ann_id += 1
    annotations.append(
        {
            "id": ann_id,
            "image_id": 1,
            "category_id": 3,
            "iscrowd": 1,
            "segmentation": rle(np.ones((10, 20), dtype=bool)),
        }
    )
    path = root / "truth.json"
    path.write_text(
        json.dumps(
            {"categories": categories, "images": images, "annotations": annotations}
        )
    )
    return path


class ModanetQueriesTest(unittest.TestCase):
    def test_per_class_limit_seed_classes_and_masks(self):
        with TemporaryDirectory() as tmp:
            truth = write_truth(Path(tmp))
            first = queries.modanet_queries(truth, Path(tmp), per_class=3, seed=1)
            again = queries.modanet_queries(truth, Path(tmp), per_class=3, seed=1)
            other = queries.modanet_queries(truth, Path(tmp), per_class=3, seed=2)
        counts = {}
        for q in first:
            counts[q["our_class"]] = counts.get(q["our_class"], 0) + 1
        self.assertEqual(
            counts, {"bag": 3, "footwear": 3}
        )  # umbrella is not ours, the top is crowd
        self.assertTrue(set(counts) <= CLASSES)
        self.assertEqual([q["photo"] for q in first], [q["photo"] for q in again])
        self.assertNotEqual([q["photo"] for q in first], [q["photo"] for q in other])
        q = first[0]
        self.assertTrue(q["photo"].startswith("images/val/"))
        self.assertEqual(q["score"], 1.0)
        self.assertEqual(q["mask"].dtype, bool)
        self.assertEqual(q["mask"].shape, (10, 20))
        self.assertEqual(int(q["mask"].sum()), 24)

    def test_fewer_annotations_than_per_class(self):
        with TemporaryDirectory() as tmp:
            truth = write_truth(Path(tmp))
            result = queries.modanet_queries(truth, Path(tmp), per_class=50)
        self.assertEqual(len(result), 20)


class SegmenterQueriesTest(unittest.TestCase):
    def test_sorted_by_score_skips_unknown_and_empty(self):
        masks = torch.zeros((4, 6, 8))
        masks[0, :2, :2] = 0.9
        masks[1, 2:4, 2:4] = 0.9
        masks[2, 4:, 4:] = 0.9
        masks[3, 4:, :2] = 0.9
        cls = torch.tensor([0.0, 0.0, 1.0, 2.0])
        conf = torch.tensor([0.4, 0.8, 0.9, 0.7])
        model = FakeModel(
            {
                "a.jpg": FakeResult(masks, cls, conf),
                "b.jpg": FakeResult(None, torch.zeros(0), torch.zeros(0)),
            }
        )
        out = queries.segmenter_queries(model, [Path("a.jpg"), Path("b.jpg")], conf=0.3)
        # the person (class 1) is dropped; both tops are kept; highest score first
        self.assertEqual([q["our_class"] for q in out], ["top", "bag", "top"])
        self.assertEqual([round(q["score"], 2) for q in out], [0.8, 0.7, 0.4])
        self.assertEqual({q["photo"] for q in out}, {"a.jpg"})
        self.assertEqual(out[0]["mask"].dtype, bool)
        self.assertEqual(out[0]["mask"].shape, (6, 8))
        self.assertEqual(int(out[0]["mask"].sum()), 4)
        self.assertEqual(
            model.calls[0],
            ("a.jpg", {"conf": 0.3, "retina_masks": True, "verbose": False}),
        )

    def test_no_detections(self):
        empty = FakeResult(torch.zeros((0, 6, 8)), torch.zeros(0), torch.zeros(0))
        self.assertEqual(
            queries.segmenter_queries(FakeModel({"c.jpg": empty}), [Path("c.jpg")]), []
        )
