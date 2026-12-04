"""Run the four-run class-weighting test on one rented Vast GPU, then compare the results."""

import argparse
import json
import shutil
import signal
import subprocess
import sys
import tarfile
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep, time

from vast_benchmark import KEY, REMOTE_SETUP, ROOT, connect, vast_command
from vast_full import release
from vast_resume import rent
from vast_screen import REMOTE, acquire, choose_offer, launch_command, search

LOCAL = (
    ROOT / "runs/local-clspw"
)  # subset, criteria and analysis, shared with the local test
MAX_HOURS = 6
BUDGET = 1.50
# name, cls_pw, seed; each seed's pair runs back to back
RUNS = (
    ("base-s0", 0, 0),
    ("weighted-s0", 0.25, 0),
    ("base-s1", 0, 1),
    ("weighted-s1", 0.25, 1),
)
SUBSET = "data/prepared/modanet"  # where REMOTE_SETUP expects a dataset

STATUS = f"""cd {REMOTE}
[ -f worker.exit ] && echo "WORKER $(cat worker.exit)"
for run in {" ".join(name for name, _, _ in RUNS)}; do
    [ -f clspw/$run.exit ] && echo "EXIT $run $(cat clspw/$run.exit)"
    f=clspw/$run/train/results.csv
    [ -f $f ] && echo "EPOCHS $run $(($(wc -l < $f) - 1))"
done
echo LOG
tail -c 1500 run.log clspw/*.log 2>/dev/null || true
"""


def run_loop():
    lines = ["mkdir -p clspw"]
    for name, weight, seed in RUNS:
        lines.append(f"""code=0
.venv/bin/coolhunter-vision train --data {SUBSET}/dataset.yaml --model yolo11s-seg.pt --device 0 \
    --imgsz 640 --batch 8 --epochs 20 --cls-pw {weight} --seed {seed} --project clspw/{name} \
    --validation-truth {SUBSET}/val-cleaned.masks.json > clspw/{name}.log 2>&1 || code=$?
echo "$code" > clspw/{name}.exit
[ "$code" = 0 ] || exit "$code" """)
    return "\n".join(lines) + "\n"


def stage_subset(bundle, subset):
    """Package the code and only the test's photos, which keeps the upload small."""
    with TemporaryDirectory() as directory:
        shutil.copytree(
            subset, Path(directory) / SUBSET, ignore=shutil.ignore_patterns("*.cache")
        )
        subprocess.run(
            [
                "tar",
                "--no-xattrs",
                "--exclude=__pycache__",
                "-cf",
                str(bundle),
                "-C",
                str(ROOT),
                "src",
                "README.md",
                "pyproject.toml",
                "uv.lock",
                ".python-version",
                "yolo11s-seg.pt",
                "-C",
                directory,
                "data",
            ],
            check=True,
            timeout=300,
            env={"COPYFILE_DISABLE": "1", "PATH": "/usr/bin:/bin"},
        )
    print(f"Staged {bundle.stat().st_size / 1e9:.2f} GB", flush=True)


def operate(vast, instance, output, bundle, deadline):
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

        command([*ssh, f"mkdir -p {REMOTE}"], 30)
        command([*scp, str(bundle), f"{target}:/workspace/coolhunter-input.tar"], 900)
        command(
            [
                *ssh,
                (
                    f"tar -xf /workspace/coolhunter-input.tar -C {REMOTE}"
                    " && rm /workspace/coolhunter-input.tar"
                ),
            ],
            180,
        )
        seconds = int(deadline - monotonic() - 10 * 60)
        command([*ssh, launch_command(REMOTE, REMOTE_SETUP + run_loop(), seconds)], 45)
        print(f"Remote test launched on instance {instance}", flush=True)

        fetched, epochs, answered = set(), {}, monotonic()
        while monotonic() < deadline - 240:
            sleep(60)
            try:
                status = command([*ssh, STATUS], 45, capture=True).decode(
                    errors="replace"
                )
                (output / "progress.log").write_text(status)
                exits, worker_code = {}, None
                for line in status.split("\nLOG\n")[0].splitlines():
                    words = line.split()
                    if len(words) == 3 and words[0] == "EPOCHS":
                        if int(words[2]) > epochs.get(words[1], 0):
                            epochs[words[1]] = int(words[2])
                            print(
                                f"{time():.0f} {words[1]} finished epoch {words[2]}",
                                flush=True,
                            )
                    elif len(words) == 3 and words[0] == "EXIT":
                        exits[words[1]] = int(words[2])
                    elif len(words) == 2 and words[0] == "WORKER":
                        worker_code = int(words[1])
                for name in [
                    name for name, _, _ in RUNS if name in exits.keys() - fetched
                ]:
                    fetch(command, ssh, scp, target, output, name)
                    fetched.add(name)
                    print(f"Copied {name} (exit status {exits[name]})", flush=True)
                    compare(output)
                answered = monotonic()
                if worker_code is not None and exits.keys() <= fetched:
                    command(
                        [
                            *scp,
                            f"{target}:{REMOTE}/run.log",
                            str(output / "remote.log"),
                        ],
                        60,
                    )
                    if worker_code != 0:
                        raise RuntimeError(
                            f"remote test ended with status {worker_code}"
                        )
                    return
            except (
                subprocess.SubprocessError,
                ValueError,
                OSError,
                tarfile.TarError,
            ) as exc:
                print(f"Remote polling will retry: {exc}", flush=True)
                if monotonic() - answered > 20 * 60:
                    raise RuntimeError("no successful poll for 20 minutes") from exc
        raise RuntimeError(f"test reached the {MAX_HOURS}-hour limit")


def fetch(command, ssh, scp, target, output, name):
    command(
        [
            *ssh,
            (
                f"cd {REMOTE}/clspw && tar --exclude=last.pt -cf /workspace/{name}.tar "
                f"{name}.log {name}.exit $([ -d {name} ] && echo {name})"
            ),
        ],
        180,
    )
    archive_path = output / f"{name}.tar"
    command([*scp, f"{target}:/workspace/{name}.tar", str(archive_path)], 600)
    with tarfile.open(archive_path) as archive:
        archive.extractall(output, filter="data")
    archive_path.unlink()


def compare(output):
    """Apply the saved criteria to whatever has finished. A failure here must not stop training."""
    done = subprocess.run(
        [sys.executable, str(output / "analyze.py")],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    (output / "results.txt").write_text(done.stdout + done.stderr)
    print(done.stdout + done.stderr[-1500:], flush=True)


def prepare_output(output):
    output.mkdir(parents=True, exist_ok=False)
    (output / "data").mkdir()
    shutil.copy2(
        LOCAL / "data/val-cleaned.masks.json", output / "data/val-cleaned.masks.json"
    )
    for name in ("analyze.py", "criteria.md", "subset.txt"):
        shutil.copy2(LOCAL / name, output / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out", type=Path, help="new output directory (required to rent)"
    )
    parser.add_argument(
        "--offer", type=int, help="rent this offer, if it meets the limits"
    )
    parser.add_argument("--gpu", help='only rent this GPU model, such as "RTX 5070 Ti"')
    parser.add_argument(
        "--wait",
        type=int,
        default=0,
        help="minutes to wait, after packaging, for an eligible offer",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="show the offer without renting"
    )
    args = parser.parse_args()
    vast = vast_command()
    choose = partial(
        choose_offer,
        offer_id=args.offer,
        gpu=args.gpu,
        hours=MAX_HOURS,
        budget=BUDGET,
        upload_gb=1,
    )
    if args.dry_run:
        offer = choose(search(vast))
        print(
            json.dumps(
                {
                    key: offer.get(key)
                    for key in (
                        "id",
                        "gpu_name",
                        "dph_total",
                        "dlperf",
                        "cpu_cores_effective",
                        "inet_down",
                        "inet_down_cost",
                        "reliability2",
                        "geolocation",
                    )
                },
                indent=2,
            )
        )
        return
    if not args.out:
        parser.error("--out is required to rent")
    if not (LOCAL / "data/dataset.yaml").is_file() or not KEY.is_file():
        parser.error("the test subset and the Vast SSH key must exist")
    output = args.out.resolve()
    prepare_output(output)
    with TemporaryDirectory() as directory:
        bundle = Path(directory) / "input.tar"
        stage_subset(bundle, LOCAL / "data")
        offer, instance = acquire(
            lambda: search(vast),
            lambda ident: rent(vast, ident, output.name),
            args.wait,
            choose=choose,
        )
        start = monotonic()
        try:
            (output / "instance.json").write_text(
                json.dumps(
                    {
                        "instance": instance,
                        "offer": offer["id"],
                        "gpu": offer["gpu_name"],
                        "hourly": offer["dph_total"],
                        "rented_at": time(),
                        "limit_hours": MAX_HOURS,
                        "location": offer.get("geolocation"),
                    },
                    indent=2,
                )
            )
            print(
                f"Rented {offer['gpu_name']} offer {offer['id']} as instance {instance} "
                f"at ${offer['dph_total']:.4f}/hr in {offer.get('geolocation')}",
                flush=True,
            )
            operate(vast, instance, output, bundle, start + MAX_HOURS * 3600)
        finally:
            for name in ("SIGINT", "SIGTERM", "SIGHUP"):
                signal.signal(getattr(signal, name), signal.SIG_IGN)
            release(vast, instance)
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

    for number in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, interrupted)
    main()
