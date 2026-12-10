"""The rented class-weighting test must run the same four settings as the local one."""

import shlex
import subprocess
import sys
import tarfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from test_screening import training_call

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import vast_clspw

RUNS = ["base-s0", "weighted-s0", "base-s1", "weighted-s1"]


def run_loop(root, failing="none"):
    """Execute the remote shell loop with a stand-in that records each command."""
    binary = root / ".venv/bin/coolhunter-vision"
    binary.parent.mkdir(parents=True)
    binary.write_text(
        f'#!/bin/sh\necho "$@" >> calls\ncase "$*" in *"clspw/{failing} "*) exit 1;; esac\n'
    )
    binary.chmod(0o755)
    code = subprocess.run(
        ["bash", "-c", "set -eu\n" + vast_clspw.run_loop()],
        cwd=root,
        capture_output=True,
        check=False,
    ).returncode
    calls = [shlex.split(line) for line in (root / "calls").read_text().splitlines()]
    exits = {
        path.stem: path.read_text().strip() for path in (root / "clspw").glob("*.exit")
    }
    return code, calls, exits


class RunLoopTest(unittest.TestCase):
    def test_four_runs_reach_training_with_matching_settings(self):
        with TemporaryDirectory() as directory:
            code, calls, exits = run_loop(Path(directory))
        self.assertEqual((code, exits), (0, dict.fromkeys(RUNS, "0")))
        seen = []
        for argv in calls:
            here = str(Path(__file__))
            for flag in ("--data", "--validation-truth"):
                argv[argv.index(flag) + 1] = here
            argv[argv.index("--device") + 1] = "cpu"
            run = training_call(*argv)
            seen.append(
                (
                    Path(run["project"]).name,
                    run["cls_pw"],
                    run["seed"],
                    run["model"],
                    run["imgsz"],
                    run["epochs"],
                    run["batch"],
                    run["fraction"],
                )
            )
        shared = ("yolo11s-seg.pt", 640, 20, 8, 1.0)
        self.assertEqual(
            seen,
            [
                ("base-s0", 0.0, 0, *shared),
                ("weighted-s0", 0.25, 0, *shared),
                ("base-s1", 0.0, 1, *shared),
                ("weighted-s1", 0.25, 1, *shared),
            ],
        )

    def test_a_failed_run_stops_the_test(self):
        with TemporaryDirectory() as directory:
            code, calls, exits = run_loop(Path(directory), failing="weighted-s0")
        self.assertEqual(
            (code, len(calls), exits), (1, 2, {"base-s0": "0", "weighted-s0": "1"})
        )


class BundleTest(unittest.TestCase):
    def test_only_the_subset_is_uploaded_where_the_remote_setup_expects_it(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            subset = root / "data"
            for name in (
                "dataset.yaml",
                "val-cleaned.masks.json",
                "images/train/1.jpg",
                "labels/train/1.txt",
                "labels/train.cache",
            ):
                (subset / name).parent.mkdir(parents=True, exist_ok=True)
                (subset / name).write_text("x")
            # A stand-in repo root: the real one's weights are not in git.
            repo = root / "repo"
            for name in (
                "src/coolhunter_vision/training.py",
                "README.md",
                "pyproject.toml",
                "uv.lock",
                ".python-version",
                "yolo11s-seg.pt",
            ):
                (repo / name).parent.mkdir(parents=True, exist_ok=True)
                (repo / name).write_text("x")
            bundle = root / "bundle.tar"
            with mock.patch.object(vast_clspw, "ROOT", repo):
                vast_clspw.stage_subset(bundle, subset)
            with tarfile.open(bundle) as archive:
                names = set(archive.getnames())
        prefix = "data/prepared/modanet"
        for name in (
            "dataset.yaml",
            "val-cleaned.masks.json",
            "images/train/1.jpg",
            "labels/train/1.txt",
        ):
            self.assertIn(f"{prefix}/{name}", names)
        self.assertNotIn(f"{prefix}/labels/train.cache", names)
        self.assertIn("src/coolhunter_vision/training.py", names)
        self.assertIn("uv.lock", names)
        self.assertFalse(
            [
                n
                for n in names
                if n.startswith("data/")
                and "modanet" not in n
                and n not in ("data", "data/prepared")
            ]
        )


if __name__ == "__main__":
    unittest.main()
