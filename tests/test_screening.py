"""The A/B/C screening runs must differ only in the change each one tests."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from coolhunter_vision import cli, screening


class Stop(Exception):
    pass


def training_call(*argv):
    """Run the real CLI and training code up to the Ultralytics boundary."""
    seen = {}

    class FakeYOLO:
        task = "segment"

        def __init__(self, model):
            seen["model"] = model

        def train(self, **options):
            seen.update(options)
            raise Stop

    with (
        patch.object(sys, "argv", ["coolhunter-vision", *argv]),
        patch("ultralytics.YOLO", FakeYOLO),
    ):
        try:
            cli.main()
        except Stop:
            pass
    return seen


class ScreenCommandTest(unittest.TestCase):
    def call(self, arm):
        here = str(Path(__file__))
        return training_call(
            "screen",
            arm,
            "--device",
            "cpu",
            "--data",
            here,
            "--validation-truth",
            here,
            "--project",
            "out",
        )

    def test_arms_change_only_model_or_resolution(self):
        a, b, c = (self.call(arm) for arm in "ABC")
        self.assertEqual((a["model"], a["imgsz"]), ("yolo11s-seg.pt", 640))
        self.assertEqual((b["model"], b["imgsz"]), ("yolo11m-seg.pt", 640))
        self.assertEqual((c["model"], c["imgsz"]), ("yolo11s-seg.pt", 960))
        for run in (a, b, c):
            self.assertEqual(
                (run["fraction"], run["epochs"], run["batch"], run["seed"]),
                (0.25, 20, 8, 0),
            )

    def test_each_arm_saves_to_its_own_directory(self):
        self.assertEqual(self.call("B")["project"], str(Path("out/B").resolve()))

    def test_plain_training_still_uses_all_data(self):
        run = training_call("train", "--device", "cpu", "--data", str(Path(__file__)))
        self.assertEqual(run["fraction"], 1.0)


class SummaryTest(unittest.TestCase):
    def test_pass_mark_is_two_points_over_a(self):
        rows = screening.summarize(
            {
                "A": {"mask_map50_95": 0.500, "mask_map75": 0.550},
                "B": {"mask_map50_95": 0.521, "mask_map75": 0.580},
                "C": {"mask_map50_95": 0.519, "mask_map75": 0.560},
            }
        )
        self.assertEqual([row["passes"] for row in rows], [None, True, False])
        self.assertAlmostEqual(rows[1]["delta_points"], 2.1)
        self.assertAlmostEqual(rows[1]["delta75_points"], 3.0)

    def test_no_comparison_without_the_baseline(self):
        with self.assertRaises(ValueError):
            screening.summarize({"B": {"mask_map50_95": 0.5, "mask_map75": 0.5}})


if __name__ == "__main__":
    unittest.main()
