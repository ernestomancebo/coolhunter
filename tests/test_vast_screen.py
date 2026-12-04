"""The screening launcher must respect the price cap and survive a failed arm."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import vast_screen


def offer(ident, price, speed, **extra):
    return {
        "id": ident,
        "dph_total": price,
        "dlperf": speed,
        "duration": 48 * 3600,
        "inet_down_cost": 0.002,
        "inet_up_cost": 0.002,
        **extra,
    }


class OfferTest(unittest.TestCase):
    def test_picks_best_speed_per_dollar_strictly_under_cap(self):
        chosen = vast_screen.choose_offer(
            [
                offer(1, 0.20, 500),
                offer(2, 0.19, 60),
                offer(3, 0.15, 55),
                offer(4, 0.10, 90, duration=3600),
                offer(5, 0.10, 90, inet_down_cost=0.5),
            ]
        )
        self.assertEqual(chosen["id"], 3)

    def test_no_eligible_offer(self):
        with self.assertRaises(ValueError):
            vast_screen.choose_offer([offer(1, 0.25, 90)])


class SelectionTest(unittest.TestCase):
    def test_requested_offer_is_used_only_if_eligible(self):
        offers = [offer(1, 0.15, 90), offer(2, 0.19, 60), offer(3, 0.25, 200)]
        self.assertEqual(vast_screen.choose_offer(offers, 2)["id"], 2)
        with self.assertRaises(ValueError):
            vast_screen.choose_offer(offers, 3)


class LocationTest(unittest.TestCase):
    def test_gpu_and_country_must_both_match(self):
        offers = [
            offer(1, 0.10, 90, gpu_name="RTX 3090", geolocation="Vietnam, VN"),
            offer(2, 0.10, 90, gpu_name="RTX 5070 Ti", geolocation="Czechia, CZ"),
            offer(3, 0.19, 60, gpu_name="RTX 5070 Ti", geolocation="Vietnam, VN"),
        ]
        chosen = vast_screen.choose_offer(offers, gpu="RTX 5070 Ti", country="VN")
        self.assertEqual(chosen["id"], 3)
        with self.assertRaises(ValueError):
            vast_screen.choose_offer(offers, gpu="RTX 5070 Ti", country="CN")


class WaitTest(unittest.TestCase):
    def acquire(self, listings, replies, minutes):
        listings, replies, clock = iter(listings), iter(replies), [0]

        def rent(offer_id):
            reply = next(replies)
            if isinstance(reply, Exception):
                raise reply
            return reply

        return vast_screen.acquire(
            lambda: next(listings, []),
            rent,
            minutes,
            now=lambda: clock[0],
            pause=lambda seconds: clock.__setitem__(0, clock[0] + seconds),
        )

    def test_waits_through_missing_and_declined_offers(self):
        listed = [offer(7, 0.19, 60)]
        chosen, instance = self.acquire(
            [[], listed, listed], [RuntimeError("gone"), 99], 5
        )
        self.assertEqual((chosen["id"], instance), (7, 99))

    def test_gives_up_at_the_deadline(self):
        with self.assertRaises(ValueError):
            self.acquire([], [], 2)

    def test_without_waiting_a_declined_rental_is_final(self):
        with self.assertRaises(RuntimeError):
            self.acquire([[offer(7, 0.19, 60)]] * 3, [RuntimeError("gone"), 99], 0)


class CombineTest(unittest.TestCase):
    def test_arms_from_separate_machines_are_compared(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for arm, score in (("A", 0.50), ("B", 0.53), ("C", 0.51)):
                path = root / arm / f"screen/{arm}/train/validation/metrics.json"
                path.parent.mkdir(parents=True)
                path.write_text(
                    json.dumps(
                        {
                            "mask_map50_95": score,
                            "mask_map75": score,
                            "ground_truth_sha256": "same",
                        }
                    )
                )
            reports = vast_screen.collect([root / "A", root / "B", root / "C"])
            self.assertEqual(sorted(reports), ["A", "B", "C"])
            path.write_text(
                json.dumps(
                    {
                        "mask_map50_95": 0.5,
                        "mask_map75": 0.5,
                        "ground_truth_sha256": "other",
                    }
                )
            )
            with self.assertRaises(ValueError):
                vast_screen.collect([root / "A", root / "C"])


class LaunchTest(unittest.TestCase):
    def test_launch_returns_while_the_worker_keeps_running(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            start = monotonic()
            # Capturing output holds the pipe open the way an SSH session does.
            subprocess.run(
                ["bash", "-c", vast_screen.launch_command(root, "sleep 3; exit 7", 60)],
                capture_output=True,
                check=True,
                timeout=20,
                env=timeout_env(root),
            )
            self.assertLess(monotonic() - start, 2)
            self.assertFalse((root / "worker.exit").exists())
            while not (root / "worker.exit").exists() and monotonic() - start < 15:
                sleep(0.1)
            sleep(0.1)
            self.assertEqual((root / "worker.exit").read_text().strip(), "7")


def timeout_env(root):
    """Stand in for GNU timeout, which the Linux host has and macOS lacks."""
    shim = root / "timeout"
    shim.write_text('#!/bin/sh\nshift 3\nexec "$@"\n')
    shim.chmod(0o755)
    return {**os.environ, "PATH": f"{root}:{os.environ['PATH']}"}


class ArmLoopTest(unittest.TestCase):
    def run_loop(self, failing, arms="ABC"):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / ".venv/bin/coolhunter-vision"
            binary.parent.mkdir(parents=True)
            binary.write_text(f'#!/bin/sh\n[ "$2" != "{failing}" ]\n')
            binary.chmod(0o755)
            code = subprocess.run(
                ["bash", "-c", "set -eu\n" + vast_screen.arm_loop(arms)],
                cwd=root,
                capture_output=True,
                check=False,
            ).returncode
            exits = {
                path.stem: path.read_text().strip()
                for path in (root / "screen").glob("*.exit")
            }
            return code, exits

    def test_failed_candidate_does_not_stop_the_next_one(self):
        self.assertEqual(self.run_loop("B"), (0, {"A": "0", "B": "1", "C": "0"}))

    def test_only_selected_arm_runs(self):
        self.assertEqual(self.run_loop("none", "C"), (0, {"C": "0"}))

    def test_failed_baseline_stops_the_screen(self):
        self.assertEqual(self.run_loop("A"), (1, {"A": "1"}))


if __name__ == "__main__":
    unittest.main()
