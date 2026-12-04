"""Resume CUDA training on a specific Vast offer and retain local checkpoints."""

import argparse
import json
import shlex
import signal
import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep, time

from vast_benchmark import (
    BASE_IMAGE,
    BUDGET,
    DISK_GB,
    KEY,
    MAX_RATE,
    REMOTE_SETUP,
    ROOT,
    connect,
    destroy,
    stage,
    vast_command,
)

MAX_HOURS = 24
REMOTE = "/workspace/coolhunter"
QUERY = (
    "num_gpus=1 cpu_arch=amd64 gpu_arch=nvidia gpu_ram>=16 cpu_ram>=16 "
    "cpu_cores_effective>=4 disk_space>=32 reliability>=0.99 cuda_vers>=13.2 "
    "direct_port_count>=1 inet_down>=100 duration>=1 gpu_name=RTX_4070S_Ti"
)


def offer_for_resume(vast, offer_id):
    offers = vast(
        "search", "offers", QUERY, "--on-demand", "--storage", DISK_GB, "--limit", 100
    )
    if isinstance(offers, dict):
        offers = offers["offers"]
    # Allow for packages, dataset, and up to one checkpoint transfer per epoch.
    eligible = [
        item
        for item in offers
        if item["duration"] >= MAX_HOURS * 3600
        and item["dph_total"] <= MAX_RATE
        and MAX_HOURS * item["dph_total"]
        + 20 * item["inet_down_cost"]
        + 10 * item["inet_up_cost"]
        <= BUDGET
    ]
    if not eligible:
        raise ValueError(
            "No RTX 4070 Ti Super offer meets the price, duration, and budget limits"
        )
    return min(eligible, key=lambda item: (item["id"] != offer_id, item["dph_total"]))


def rent(vast, offer_id, label):
    try:
        reply = vast(
            "create",
            "instance",
            offer_id,
            "--image",
            BASE_IMAGE,
            "--disk",
            DISK_GB,
            "--label",
            label,
            "--ssh",
            "--direct",
            "--cancel-unavail",
        )
        if not reply.get("success") or not reply.get("new_contract"):
            raise RuntimeError(f"Vast declined offer {offer_id}")
        return reply["new_contract"]
    except RuntimeError, ValueError, subprocess.TimeoutExpired:
        for item in vast("show", "instances"):
            if item.get("label") == label:
                destroy(vast, item["id"])
        raise


def operate(vast, instance, output, bundle, source, initial_epoch, deadline, cleaned):
    with (output / "transport.log").open("ab", buffering=0) as log:
        try:
            vast("attach", "ssh", instance, KEY.with_suffix(".pub"), raw=False)
        except RuntimeError as exc:
            log.write(f"SSH attach response: {exc}\n".encode())
        ssh, scp, target = connect(
            vast, instance, output, min(deadline, monotonic() + 720)
        )

        def command(argv, seconds, *, capture=False):
            remaining = min(seconds, max(1, deadline - monotonic()))
            return subprocess.run(
                argv,
                check=True,
                timeout=remaining,
                stdout=subprocess.PIPE if capture else log,
                stderr=log,
            ).stdout

        command([*ssh, f"mkdir -p {REMOTE}/training/weights"], 30)
        command([*scp, str(bundle), f"{target}:/workspace/coolhunter-input.tar"], 900)
        command(
            [
                *ssh,
                (
                    f"tar -xf /workspace/coolhunter-input.tar -C {REMOTE}"
                    " && rm /workspace/coolhunter-input.tar"
                ),
            ],
            240,
        )
        best = source.with_name("best.pt")
        if best.is_file():
            command(
                [*scp, str(best), f"{target}:{REMOTE}/training/weights/best.pt"], 90
            )
        seconds = int(deadline - monotonic() - 8 * 60)
        if seconds <= 0:
            raise RuntimeError("insufficient time after provisioning")
        validation = ""
        if cleaned:
            command([*scp, str(cleaned), f"{target}:{REMOTE}/cleaned.masks.json"], 120)
            command(
                [
                    *scp,
                    str(ROOT / "scripts/validation_snapshot.py"),
                    f"{target}:{REMOTE}/validation_snapshot.py",
                ],
                45,
            )
            validation = """
.venv/bin/python validation_snapshot.py --source data/prepared/modanet \
  --output clean-view --cleaned cleaned.masks.json
"""
        flags = (
            (
                "--data clean-view/dataset.yaml --validation-truth cleaned.masks.json "
                "--original-validation-truth data/prepared/modanet/val.masks.json"
            )
            if cleaned
            else ""
        )
        worker = (
            REMOTE_SETUP
            + validation
            + f"""
.venv/bin/coolhunter-vision train --resume input/last.pt --device 0 \
  --save-dir {REMOTE}/training --sync-checkpoint {flags}
"""
        )
        supervisor = (
            f"cd {REMOTE} && (timeout -k 30 {seconds} bash -c {shlex.quote(worker)}; "
            'code=$?; printf "%s\\n" "$code" > worker.exit)'
        )
        worker_command = (
            f"cd {REMOTE} && bash -c {shlex.quote(supervisor)} >run.log 2>&1"
        )
        process = subprocess.Popen(
            [*ssh, worker_command], stdin=subprocess.DEVNULL, stdout=log, stderr=log
        )
        print(f"Remote worker launched on instance {instance}", flush=True)
        last = initial_epoch
        exit_code = None
        while monotonic() < deadline - 150:
            try:
                status = command(
                    [
                        *ssh,
                        (
                            f"cd {REMOTE}; "
                            "printf 'CHECKPOINT '; cat training/resume.epoch 2>/dev/null || echo 0; "
                            "printf 'EXIT '; cat worker.exit 2>/dev/null || echo running; "
                            "tail -c 3500 run.log 2>/dev/null || true"
                        ),
                    ],
                    30,
                    capture=True,
                ).decode(errors="replace")
                (output / "progress.log").write_text(status)
                for line in status.splitlines():
                    if line.startswith("CHECKPOINT "):
                        epoch = int(line.split()[1])
                        if epoch > last:
                            checkpoint = output / "resume.partial"
                            command(
                                [
                                    *scp,
                                    f"{target}:{REMOTE}/training/resume.pt",
                                    str(checkpoint),
                                ],
                                180,
                            )
                            checkpoint.replace(output / "resume.pt")
                            command(
                                [
                                    *scp,
                                    f"{target}:{REMOTE}/training/results.csv",
                                    str(output / "results.csv"),
                                ],
                                45,
                            )
                            last = epoch
                            print(f"Copied checkpoint for epoch {last}", flush=True)
                    elif line.startswith("EXIT ") and line.split()[1] != "running":
                        exit_code = int(line.split()[1])
                if exit_code is not None:
                    break
                if process.poll() is not None:
                    raise RuntimeError(
                        f"training SSH session ended with status {process.returncode}"
                    )
            except (subprocess.SubprocessError, ValueError, OSError) as exc:
                print(f"Remote polling will retry: {exc}", flush=True)
            sleep(30)

        command([*scp, f"{target}:{REMOTE}/run.log", str(output / "remote.log")], 45)
        command(
            [
                *ssh,
                f"cd {REMOTE} && tar -cf /workspace/coolhunter-results.tar training",
            ],
            60,
        )
        command(
            [
                *scp,
                f"{target}:/workspace/coolhunter-results.tar",
                str(output / "results.tar"),
            ],
            125,
        )
        with tarfile.open(output / "results.tar") as archive:
            archive.extractall(output, filter="data")
        if exit_code != 0:
            raise RuntimeError(
                f"remote training ended with status {exit_code}; last copied epoch {last}"
            )
        print(f"Remote training completed at epoch {last}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offer", type=int, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cleaned-validation", type=Path)
    args = parser.parse_args()
    if args.cleaned_validation and not args.cleaned_validation.is_file():
        parser.error("--cleaned-validation must point to an existing mask manifest")
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=True)
    try:
        with (output / "launch.claim").open("x") as claim:
            claim.write(f"{int(time())}\n")
    except FileExistsError:
        return
    vast = vast_command()
    with TemporaryDirectory() as directory:
        temp = Path(directory)
        bundle = temp / "input.tar"
        epoch = stage(bundle, temp, args.checkpoint.resolve())
        offer = offer_for_resume(vast, args.offer)
        offer_id = offer["id"]
        start = monotonic()
        instance = rent(vast, offer_id, output.name)
        try:
            (output / "instance.json").write_text(
                json.dumps(
                    {
                        "instance": instance,
                        "offer": offer_id,
                        "hourly": offer["dph_total"],
                        "starting_epoch": epoch + 1,
                        "rented_at": time(),
                        "limit_hours": MAX_HOURS,
                    },
                    indent=2,
                )
            )
            print(f"Rented offer {offer_id} as instance {instance}", flush=True)
            operate(
                vast,
                instance,
                output,
                bundle,
                args.checkpoint.resolve(),
                epoch,
                start + MAX_HOURS * 3600,
                args.cleaned_validation,
            )
        finally:
            destroy(vast, instance)
            elapsed = monotonic() - start
            (output / "billing-estimate.json").write_text(
                json.dumps(
                    {
                        "instance": instance,
                        "elapsed_seconds": elapsed,
                        "compute_and_disk_usd": elapsed * offer["dph_total"] / 3600,
                    },
                    indent=2,
                )
            )
            print(f"Released instance {instance}.", flush=True)


if __name__ == "__main__":

    def interrupted(signum, _frame):
        raise KeyboardInterrupt(f"signal {signum}")

    signal.signal(signal.SIGTERM, interrupted)
    main()
