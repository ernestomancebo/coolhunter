"""Replay epoch 20 with cleaned shoe labels on the existing Vast instance."""

import argparse
import json
import os
import signal
import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, time

from vast_benchmark import ROOT, connect, destroy, vast_command

REMOTE = "/workspace/coolhunter"
WORK = f"{REMOTE}/clean-validation-replay"
CLEANED = (
    ROOT
    / "runs/diagnostics-full-validation/validation-shoe-duplicates-collapsed.masks.json"
)


def take_over(baseline, instance):
    paused = json.loads((baseline / "paused-supervisor.json").read_bytes())
    if paused["instance"] != instance:
        raise ValueError("paused supervisor belongs to a different Vast instance")
    pid = int(paused["pid"])
    process = subprocess.run(
        ["/bin/ps", "-p", str(pid), "-o", "stat=,command="],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if (
        not process.startswith("T")
        or "scripts/vast_resume.py --offer 38951087" not in process
    ):
        raise RuntimeError("could not identify the paused supervisor")
    os.kill(pid, signal.SIGKILL)
    subprocess.run(
        ["/bin/launchctl", "remove", "local.coolhunter.vast-resume"],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def replay(baseline, output):
    output.mkdir(parents=True, exist_ok=True)
    try:
        with (output / "launch.claim").open("x") as claim:
            claim.write(f"{int(time())}\n")
    except FileExistsError:
        return

    lease = json.loads((baseline / "instance.json").read_bytes())
    instance = lease["instance"]
    remaining = lease["rented_at"] + lease["limit_hours"] * 3600 - time()
    if remaining < 25 * 60:
        raise RuntimeError(
            "the existing Vast rental has insufficient time for the replay"
        )
    vast = vast_command()
    ssh, scp, target = connect(vast, instance, output, monotonic() + 60)
    marker = subprocess.run(
        [*ssh, f"cat {REMOTE}/training/resume.epoch"],
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    ).stdout
    if marker.strip() != "19":
        raise RuntimeError(
            "the Vast worker does not have the expected epoch-19 checkpoint"
        )

    take_over(baseline, instance)
    (output / "instance.json").write_text(json.dumps(lease, indent=2) + "\n")
    print(f"Using existing Vast instance {instance}, replaying epoch 20", flush=True)
    start = monotonic()
    try:
        with (
            TemporaryDirectory() as directory,
            (output / "progress.log").open("wb") as log,
        ):
            bundle = Path(directory) / "replay.tar"
            with tarfile.open(bundle, "w") as archive:
                for path in (ROOT / "src/coolhunter_vision").glob("*.py"):
                    archive.add(path, arcname=f"src/coolhunter_vision/{path.name}")
                archive.add(
                    ROOT / "scripts/validation_snapshot.py",
                    arcname="validation_snapshot.py",
                )
                archive.add(CLEANED, arcname="cleaned.masks.json")

            def command(argv, timeout):
                subprocess.run(
                    argv,
                    check=True,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    timeout=timeout,
                )

            command([*ssh, f"mkdir -p {WORK}"], 30)
            command([*scp, str(bundle), f"{target}:{WORK}/replay.tar"], 120)
            remote = f"""
set -eu
cd {REMOTE}
tar -xf {WORK}/replay.tar -C {WORK}
.venv/bin/python {WORK}/validation_snapshot.py --source data/prepared/modanet \
  --output {WORK}/view --cleaned {WORK}/cleaned.masks.json
export PYTHONPATH={WORK}/src
.venv/bin/python -m coolhunter_vision.cli train --resume training/resume.pt --device 0 \
  --data {WORK}/view/dataset.yaml --save-dir {WORK}/epoch20 --benchmark-epochs 1 \
  --validation-truth {WORK}/cleaned.masks.json \
  --original-validation-truth data/prepared/modanet/val.masks.json
"""
            command([*ssh, remote], min(45 * 60, remaining - 180))
            command([*ssh, f"tar -cf {WORK}/results.tar -C {WORK} epoch20"], 90)
            command(
                [*scp, f"{target}:{WORK}/results.tar", str(output / "results.tar")], 180
            )
            with tarfile.open(output / "results.tar") as archive:
                archive.extractall(output, filter="data")
        result = output / "epoch20"
        run = json.loads((result / "training.json").read_bytes())
        if run["start_epoch"] != 20 or run["completed_epoch"] != 20:
            raise RuntimeError("the replay did not complete exactly epoch 20")
        clean = json.loads((result / "validation/metrics.json").read_bytes())
        original = json.loads(
            (result / "validation/original-metrics.json").read_bytes()
        )
        print(
            f"Epoch 20 | {clean['mask_map50_95']:.4%} cleaned | "
            f"{original['mask_map50_95']:.4%} original",
            flush=True,
        )
    finally:
        destroy(vast, instance)
        (output / "release.json").write_text(
            json.dumps(
                {
                    "instance": instance,
                    "released_at": time(),
                    "replay_seconds": monotonic() - start,
                    "rental_compute_and_disk_usd": (time() - lease["rented_at"])
                    * lease["hourly"]
                    / 3600,
                },
                indent=2,
            )
            + "\n"
        )
        print(f"Released Vast instance {instance}", flush=True)


if __name__ == "__main__":

    def interrupted(signum, _frame):
        raise KeyboardInterrupt(f"signal {signum}")

    signal.signal(signal.SIGTERM, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    replay(args.baseline.resolve(), args.out.resolve())
