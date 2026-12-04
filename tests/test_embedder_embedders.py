"""Embedders must give unit-norm float32 vectors from any PIL image mode."""

import os
import sys
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/embedder_eval"))
import embedders


class ToRgbTests(unittest.TestCase):
    def test_modes_become_rgb_with_same_size(self):
        for mode in ("RGBA", "L", "CMYK"):
            with self.subTest(mode=mode):
                out = embedders.to_rgb(Image.new(mode, (7, 5)))
                self.assertEqual(out.mode, "RGB")
                self.assertEqual(out.size, (7, 5))

    def test_transparent_pixels_become_white(self):
        out = embedders.to_rgb(Image.new("RGBA", (2, 2), (0, 0, 0, 0)))
        self.assertEqual(out.getpixel((0, 0)), (255, 255, 255))


class NormaliseTests(unittest.TestCase):
    def test_rows_have_unit_norm_float32(self):
        out = embedders.normalise(np.array([[3.0, 4.0], [1.0, 0.0]]))
        self.assertEqual(out.dtype, np.float32)
        np.testing.assert_allclose(np.linalg.norm(out, axis=1), 1.0, atol=1e-6)

    def test_nan_and_inf_raise(self):
        for bad in (np.nan, np.inf):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                embedders.normalise(np.array([[1.0, bad]]))


class LoadEmbedderTests(unittest.TestCase):
    def test_unknown_name_raises(self):
        with self.assertRaises(ValueError):
            embedders.load_embedder("nope")


class RevisionTests(unittest.TestCase):
    def test_fashionclip_revision_is_a_pinned_commit_hash(self):
        self.assertRegex(embedders.FASHIONCLIP_REVISION, r"^[0-9a-f]{40}$")


@unittest.skipUnless(
    os.environ.get("EMBEDDER_WEIGHTS") == "1",
    "set EMBEDDER_WEIGHTS=1 to download weights",
)
class WeightsTests(unittest.TestCase):
    def test_each_embedder_returns_unit_vectors(self):
        for name in ("fashionclip", "dinov2", "openclip"):
            with self.subTest(name=name):
                embedder = embedders.load_embedder(name, device="cpu")
                self.assertEqual(embedder.name, name)
                out = embedder.embed(
                    [Image.new("RGB", (300, 200)), Image.new("RGBA", (100, 100))]
                )
                self.assertEqual(out.shape[0], 2)
                self.assertEqual(out.dtype, np.float32)
                np.testing.assert_allclose(np.linalg.norm(out, axis=1), 1.0, atol=1e-4)
                print(name, out.shape)


if __name__ == "__main__":
    unittest.main()
