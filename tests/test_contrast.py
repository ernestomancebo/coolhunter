"""CLAHE must change only lightness, and evaluation must feed the model the enhanced photo."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from coolhunter_vision import contrast, experiments


def dull_photo():
    """A low-contrast, coloured photo: lightness packed into a narrow band."""
    rng = np.random.default_rng(0)
    base = rng.integers(100, 130, size=(64, 96, 1), dtype=np.uint8)
    tint = np.array([[[0, 10, 20]]], dtype=np.uint8)
    return np.clip(base + tint, 0, 255).astype(np.uint8)


class EnhanceTest(unittest.TestCase):
    def test_widens_lightness_range(self):
        photo = dull_photo()
        out = contrast.enhance(photo)
        before = cv2.cvtColor(photo, cv2.COLOR_BGR2LAB)[..., 0].std()
        after = cv2.cvtColor(out, cv2.COLOR_BGR2LAB)[..., 0].std()
        self.assertGreater(after, before * 1.5)

    def test_keeps_shape_and_type(self):
        photo = dull_photo()
        out = contrast.enhance(photo)
        self.assertEqual((out.shape, out.dtype), (photo.shape, photo.dtype))

    def test_leaves_the_input_untouched(self):
        photo = dull_photo()
        copy = photo.copy()
        contrast.enhance(photo)
        np.testing.assert_array_equal(photo, copy)

    def test_colour_channels_are_not_equalised(self):
        photo = dull_photo()
        out = cv2.cvtColor(contrast.enhance(photo), cv2.COLOR_BGR2LAB)
        original = cv2.cvtColor(photo, cv2.COLOR_BGR2LAB)
        # a and b only move by colour-space rounding on the round trip
        self.assertLessEqual(
            np.abs(out[..., 1:].astype(int) - original[..., 1:]).max(), 3
        )

    def test_a_flat_clip_limit_of_zero_is_rejected(self):
        with self.assertRaises(ValueError):
            contrast.enhance(dull_photo(), clip_limit=0)


def photo_with_lightness(level):
    """A neutral photo whose Lab lightness is `level` (0-255)."""
    lab = np.zeros((32, 48, 3), np.uint8)
    lab[...] = (level, 128, 128)
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


class BrightenDarkTest(unittest.TestCase):
    def mean_l(self, photo):
        return cv2.cvtColor(photo, cv2.COLOR_BGR2LAB)[..., 0].mean()

    def test_dark_photo_moves_towards_the_target(self):
        photo = photo_with_lightness(70)
        out = contrast.brighten_dark(photo)
        self.assertGreater(self.mean_l(out), 110)
        self.assertLess(self.mean_l(out), 135)

    def test_bright_photo_is_returned_unchanged(self):
        photo = photo_with_lightness(150)
        np.testing.assert_array_equal(contrast.brighten_dark(photo), photo)

    def test_only_brightens_and_is_limited_for_very_dark_photos(self):
        photo = photo_with_lightness(10)
        out = contrast.brighten_dark(photo)
        self.assertGreaterEqual(self.mean_l(out), self.mean_l(photo))
        # gamma is limited, so a nearly black photo is not stretched to mid-grey
        self.assertLess(self.mean_l(out), 60)

    def test_is_dark_matches_the_threshold(self):
        self.assertTrue(contrast.is_dark(photo_with_lightness(99)))
        self.assertFalse(contrast.is_dark(photo_with_lightness(101)))


class FakeModel:
    names = {0: "top"}  # noqa: RUF012

    def __init__(self):
        self.seen = []

    def predict(self, source, **settings):
        self.seen.append(source)
        return [type("Result", (), {"masks": None})()]


class EvaluateUsesEnhancementTest(unittest.TestCase):
    def run_evaluation(self, clahe, gamma=None):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            photo = dull_photo()
            cv2.imwrite(str(root / "a.png"), photo)
            truth = root / "truth.json"
            truth.write_text(
                '{"categories":[{"id":1,"name":"top"}],'
                '"images":[{"id":1,"file_name":"a.png","width":96,"height":64}],'
                '"annotations":[]}'
            )
            model = FakeModel()
            experiments.evaluate(
                model,
                truth,
                root,
                root / "out",
                "cpu",
                640,
                name={"run": "x"},
                gallery=False,
                clahe=clahe,
                gamma=gamma,
            )
            return model.seen, photo

    def test_off_by_default_passes_the_file_path(self):
        seen, _ = self.run_evaluation(None)
        self.assertTrue(all(isinstance(source, str) for source in seen))

    def test_on_passes_the_enhanced_array(self):
        seen, photo = self.run_evaluation(contrast.DEFAULT)
        arrays = [source for source in seen if not isinstance(source, str)]
        self.assertTrue(arrays)
        np.testing.assert_array_equal(arrays[0], contrast.enhance(photo))

    def test_gamma_passes_a_brightened_array_for_a_dark_photo(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            dark = photo_with_lightness(70)
            cv2.imwrite(str(root / "a.png"), dark)
            truth = root / "truth.json"
            truth.write_text(
                '{"categories":[{"id":1,"name":"top"}],'
                '"images":[{"id":1,"file_name":"a.png","width":48,"height":32}],'
                '"annotations":[]}'
            )
            model = FakeModel()
            experiments.evaluate(
                model,
                truth,
                root,
                root / "out",
                "cpu",
                640,
                name={"run": "x"},
                gallery=False,
                gamma=True,
            )
        arrays = [source for source in model.seen if not isinstance(source, str)]
        np.testing.assert_array_equal(arrays[0], contrast.brighten_dark(dark))


class EvaluateCommandTest(unittest.TestCase):
    def call(self, *extra):
        import sys
        from unittest.mock import patch

        from coolhunter_vision import cli

        here = str(Path(__file__))
        seen = {}

        class Model:
            task = "segment"
            ckpt_path = here

            def __init__(self, model):
                pass

        argv = [
            "coolhunter-vision",
            "evaluate",
            "--device",
            "cpu",
            "--model",
            here,
            "--truth",
            here,
            "--images",
            here,
            "--project",
            "out",
            *extra,
        ]
        with (
            patch.object(sys, "argv", argv),
            patch("ultralytics.YOLO", Model),
            patch(
                "ultralytics.utils.files.increment_path", lambda *a, **k: Path("out")
            ),
            patch.object(experiments, "evaluate", lambda *a, **k: seen.update(k)),
        ):
            cli.main()
        return seen

    def test_flag_turns_on_the_fixed_default_settings(self):
        self.assertEqual(self.call("--clahe")["clahe"], contrast.DEFAULT)

    def test_off_without_the_flag(self):
        self.assertIsNone(self.call()["clahe"])
        self.assertFalse(self.call()["gamma"])

    def test_gamma_flag(self):
        self.assertTrue(self.call("--gamma")["gamma"])


if __name__ == "__main__":
    unittest.main()
