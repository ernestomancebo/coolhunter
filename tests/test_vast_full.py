"""The full-run launcher must train the right model and never lose its way back to a checkpoint."""

import shlex
import sys
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import ClassVar
from unittest.mock import patch

import torch

from coolhunter_vision import cli

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).parent))
import vast_full
import vast_screen
from test_screening import training_call


class Stop(Exception):
    pass


def run_worker_command(command):
    """Feed the remote command through the real CLI up to the Ultralytics boundary."""
    seen = {"callbacks": []}
    argv = shlex.split(command)[1:]
    here = str(Path(__file__))
    # The remote input files do not exist here, so point each one at a file that does.
    for flag in (
        "--data",
        "--resume",
        "--validation-truth",
        "--original-validation-truth",
    ):
        if flag in argv:
            argv[argv.index(flag) + 1] = here

    class FakeYOLO:
        task = "segment"
        ckpt: ClassVar = {"optimizer": {}, "epoch": 3}

        def __init__(self, model):
            seen["model"] = model

        def add_callback(self, event, function):
            seen["callbacks"].append((event, function.__name__))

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


SYNC = ("on_model_save", "snapshot_checkpoint")


class WorkerCommandTest(unittest.TestCase):
    def test_new_run_is_arm_c_on_all_the_data_with_checkpoint_sync(self):
        run = run_worker_command(vast_full.train_command(resume=False))
        self.assertEqual(
            (
                run["model"],
                run["imgsz"],
                run["batch"],
                run["epochs"],
                run["patience"],
                run["fraction"],
                run["seed"],
            ),
            ("yolo11s-seg.pt", 960, 8, 100, 20, 1.0, 0),
        )
        self.assertTrue(run["project"].endswith("/full"))
        self.assertIn(SYNC, run["callbacks"])

    def test_resumed_run_keeps_the_same_output_directory_and_sync(self):
        run = run_worker_command(vast_full.train_command(resume=True))
        self.assertTrue(run["resume"])
        self.assertEqual(run["save_dir"], f"{vast_full.REMOTE}/full/train")
        self.assertIn(SYNC, run["callbacks"])


class CloseMosaicTest(unittest.TestCase):
    def test_resume_command_can_turn_mosaic_off_for_the_remaining_epochs(self):
        command = vast_full.train_command(resume=True, close_mosaic=25)
        self.assertIn("--close-mosaic 25", command)
        self.assertEqual(run_worker_command(command)["close_mosaic"], 25)

    def test_resume_without_the_option_leaves_the_checkpoint_schedule_alone(self):
        command = vast_full.train_command(resume=True)
        self.assertNotIn("close-mosaic", command)
        self.assertNotIn("close_mosaic", run_worker_command(command))

    def test_a_new_run_never_gets_the_option(self):
        self.assertNotIn(
            "close-mosaic", vast_full.train_command(resume=False, close_mosaic=25)
        )

    def test_the_option_without_a_resume_checkpoint_is_refused(self):
        from contextlib import redirect_stderr
        from io import StringIO

        errors = StringIO()
        with redirect_stderr(errors), self.assertRaises(SystemExit):
            training_call(
                "train",
                "--device",
                "cpu",
                "--data",
                str(Path(__file__)),
                "--close-mosaic",
                "5",
            )
        self.assertIn("--close-mosaic requires --resume", errors.getvalue())

    def test_a_non_positive_count_is_refused(self):
        from contextlib import redirect_stderr
        from io import StringIO

        errors = StringIO()
        with redirect_stderr(errors), self.assertRaises(SystemExit):
            run_worker_command(vast_full.train_command(resume=True, close_mosaic=0))
        self.assertIn(
            "--close-mosaic must be a positive number of epochs", errors.getvalue()
        )


class DatasetChoiceTest(unittest.TestCase):
    SHOES = "data/prepared/modanet-shoes"

    def test_training_scores_against_the_chosen_datasets_masks(self):
        run = vast_full.train_command(resume=False, dataset=self.SHOES)
        self.assertIn(f"--original-validation-truth {self.SHOES}/val.masks.json", run)
        self.assertNotIn("prepared/modanet/", run)

    def test_validation_view_is_built_from_the_chosen_dataset(self):
        self.assertIn(
            f"--source {self.SHOES} ", vast_screen.snapshot_command(self.SHOES)
        )
        self.assertIn("--source data/prepared/modanet ", vast_screen.SNAPSHOT)

    def test_remote_setup_points_the_dataset_file_at_the_remote_copy(self):
        import subprocess
        from tempfile import TemporaryDirectory

        import vast_benchmark

        setup = vast_benchmark.setup_command(self.SHOES)
        sed = next(line for line in setup.splitlines() if line.startswith("sed "))
        self.assertNotIn("prepared/modanet/", setup.replace(self.SHOES, ""))
        with TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / self.SHOES / "dataset.yaml"
            target.parent.mkdir(parents=True)
            target.write_text("path: /Users/someone/elsewhere\nnames: [a]\n")
            subprocess.run(
                [
                    "sh",
                    "-c",
                    sed.replace("/workspace/coolhunter", str(root)).replace(
                        "sed -i ", "sed -i.bak "
                    ),
                ],
                cwd=root,
                check=True,
            )
            self.assertIn(f"path: {root}/{self.SHOES}\n", target.read_text())
        self.assertIn("prepared/modanet/dataset.yaml", vast_benchmark.REMOTE_SETUP)

    def test_dependency_install_retries_and_allows_slow_downloads(self):
        import os
        import subprocess
        from tempfile import TemporaryDirectory

        import vast_benchmark

        setup = vast_benchmark.setup_command("data/prepared/modanet")
        self.assertIn("UV_HTTP_TIMEOUT", setup)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            stub = bin_dir / "uv"
            stub.write_text(
                '#!/bin/sh\necho "$@" >> calls\n'
                'n=$(wc -l < calls)\n[ "$n" -ge 3 ] && exit 0\nexit 1\n'
            )
            stub.chmod(0o755)
            result = subprocess.run(
                [
                    "bash",
                    "-c",
                    "set -eu\n" + vast_benchmark.UV_SYNC.replace("sleep 20", "sleep 0"),
                ],
                cwd=root,
                env={
                    **os.environ,
                    "PATH": f"{bin_dir}:{os.environ['PATH']}",
                    "HOME": str(root),
                },
                capture_output=True,
                check=False,
            )
            calls = (root / "calls").read_text().splitlines()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(len(calls), 3)
        self.assertTrue(all("sync --locked --no-dev" in call for call in calls))

    def test_dependency_install_gives_up_after_three_failures(self):
        import os
        import subprocess
        from tempfile import TemporaryDirectory

        import vast_benchmark

        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "bin").mkdir()
            stub = root / "bin/uv"
            stub.write_text("#!/bin/sh\necho x >> calls\nexit 1\n")
            stub.chmod(0o755)
            result = subprocess.run(
                [
                    "bash",
                    "-c",
                    "set -eu\n" + vast_benchmark.UV_SYNC.replace("sleep 20", "sleep 0"),
                ],
                cwd=root,
                env={
                    **os.environ,
                    "PATH": f"{root}/bin:{os.environ['PATH']}",
                    "HOME": str(root),
                },
                capture_output=True,
                check=False,
            )
            attempts = len((root / "calls").read_text().splitlines())
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(attempts, 3)

    def test_only_the_chosen_dataset_is_uploaded(self):
        import tarfile
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("README.md", "pyproject.toml", "uv.lock", ".python-version"):
                (root / name).write_text("x")
            (root / "src").mkdir()
            for dataset in ("modanet", "modanet-shoes"):
                (root / "data/prepared" / dataset).mkdir(parents=True)
                (root / "data/prepared" / dataset / "dataset.yaml").write_text(dataset)
            bundle = root / "input.tar"
            with patch.object(vast_screen, "ROOT", root):
                vast_screen.stage(bundle, root / self.SHOES)
            with tarfile.open(bundle) as archive:
                names = archive.getnames()
        self.assertIn(f"{self.SHOES}/dataset.yaml", names)
        self.assertNotIn("data/prepared/modanet/dataset.yaml", names)


class OfferLimitTest(unittest.TestCase):
    offer: ClassVar = {
        "id": 1,
        "dph_total": 0.19,
        "dlperf": 90,
        "duration": 40 * 3600,
        "inet_down_cost": 0.002,
        "inet_up_cost": 0.002,
    }

    def choose(self, offer=None, **limits):
        return vast_screen.choose_offer([offer or self.offer], **limits)

    def test_worst_case_cost_must_fit_the_stated_budget(self):
        self.assertEqual(self.choose(hours=36, budget=8)["id"], 1)
        with self.assertRaises(ValueError):
            self.choose(hours=36, budget=5)

    def test_offer_must_stay_available_for_the_whole_limit(self):
        with self.assertRaises(ValueError):
            self.choose(hours=48, budget=20)

    def test_waiting_applies_the_same_limits(self):
        chosen, instance = vast_screen.acquire(
            lambda: [self.offer],
            lambda ident: 99,
            0,
            choose=lambda offers: self.choose(offers[0], hours=36, budget=8),
        )
        self.assertEqual((chosen["id"], instance), (1, 99))


class ResumeCheckTest(unittest.TestCase):
    def check(self, *, epoch=11, imgsz=960, optimizer=True, best=True):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "resume.pt"
            torch.save(
                {
                    "epoch": epoch,
                    "optimizer": {} if optimizer else None,
                    "train_args": {"imgsz": imgsz, "epochs": 100, "fraction": 1.0},
                },
                path,
            )
            if best:
                path.with_name("best.pt").write_bytes(b"best")
            return vast_full.check_resume(path)

    def test_reports_completed_epochs(self):
        self.assertEqual(self.check(), 12)

    def test_rejects_the_old_640_run(self):
        with self.assertRaisesRegex(ValueError, "imgsz"):
            self.check(imgsz=640)

    def test_rejects_a_finished_checkpoint(self):
        with self.assertRaisesRegex(ValueError, "resume"):
            self.check(epoch=-1, optimizer=False)

    def test_requires_the_best_weights_beside_it(self):
        with self.assertRaisesRegex(ValueError, "best.pt"):
            self.check(best=False)


class SyncTest(unittest.TestCase):
    def sync(self, root, resume, best, *, claimed=None):
        remote = {
            "full/train/resume.pt": resume,
            "full/train/weights/best.pt": best,
            "full/train/results.csv": b"epoch,time\n",
        }
        copied = []

        def download(name, destination):
            copied.append(name)
            destination.write_bytes(remote[name])

        vast_full.sync_checkpoint(
            download,
            root,
            claimed or sha256(resume).hexdigest(),
            sha256(best).hexdigest(),
        )
        return copied

    def test_best_epoch_is_transferred_only_once(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            copied = self.sync(root, b"epoch1", b"epoch1")
            self.assertNotIn("full/train/weights/best.pt", copied)
            self.assertEqual((root / "best.pt").read_bytes(), b"epoch1")

    def test_keeps_the_earlier_best_without_copying_it_again(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            self.sync(root, b"epoch1", b"epoch1")
            copied = self.sync(root, b"epoch2", b"epoch1")
            self.assertNotIn("full/train/weights/best.pt", copied)
            self.assertEqual((root / "resume.pt").read_bytes(), b"epoch2")
            self.assertEqual((root / "best.pt").read_bytes(), b"epoch1")

    def test_fetches_a_best_epoch_that_polling_missed(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            copied = self.sync(root, b"epoch3", b"epoch2")
            self.assertIn("full/train/weights/best.pt", copied)
            self.assertEqual((root / "best.pt").read_bytes(), b"epoch2")

    def test_damaged_copy_does_not_replace_the_good_checkpoint(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            self.sync(root, b"epoch1", b"epoch1")
            with self.assertRaises(ValueError):
                self.sync(
                    root, b"trunc", b"epoch1", claimed=sha256(b"epoch2").hexdigest()
                )
            self.assertEqual((root / "resume.pt").read_bytes(), b"epoch1")


class PaceTest(unittest.TestCase):
    # (epoch, seconds since this session's training started)
    def hours(self, seconds_per_epoch, epochs, elapsed_hours):
        times = [(n, n * seconds_per_epoch) for n in range(1, epochs + 1)]
        return vast_full.projected_hours(times, elapsed_hours * 3600, total_epochs=100)

    def test_projects_the_whole_run(self):
        self.assertAlmostEqual(self.hours(900, 3, 1.0), 1.0 + 97 * 900 / 3600)

    def test_one_epoch_is_not_enough_to_judge(self):
        self.assertIsNone(self.hours(900, 1, 1.0))


class ReleaseTest(unittest.TestCase):
    def test_keeps_trying_while_the_network_is_down(self):
        calls = []

        def destroy(vast, instance):
            calls.append(instance)
            if len(calls) < 4:
                raise RuntimeError("offline")

        vast_full.release(None, 7, destroy=destroy, pause=lambda seconds: None)
        self.assertEqual(len(calls), 4)

    def test_failure_says_how_to_destroy_it_by_hand(self):
        def destroy(vast, instance):
            raise RuntimeError("offline")

        with self.assertRaisesRegex(RuntimeError, "vastai destroy instance 7"):
            vast_full.release(None, 7, destroy=destroy, pause=lambda seconds: None)


if __name__ == "__main__":
    unittest.main()
