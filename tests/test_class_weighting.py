"""Rare-class weighting and the seed must reach Ultralytics, and stay off unless asked for."""

import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

from test_screening import training_call

HERE = str(Path(__file__))


def train(*extra):
    return training_call("train", "--device", "cpu", "--data", HERE, *extra)


class ClassWeightingTest(unittest.TestCase):
    def test_off_by_default_with_seed_zero(self):
        run = train()
        self.assertEqual((run["cls_pw"], run["seed"]), (0.0, 0))

    def test_requested_weight_and_seed_reach_training(self):
        run = train("--cls-pw", "0.25", "--seed", "1")
        self.assertEqual((run["cls_pw"], run["seed"]), (0.25, 1))

    def test_weight_outside_zero_to_one_is_refused_before_training(self):
        errors = StringIO()
        with redirect_stderr(errors), self.assertRaises(SystemExit):
            train("--cls-pw", "1.5")
        self.assertIn("--cls-pw must be between 0 and 1", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
