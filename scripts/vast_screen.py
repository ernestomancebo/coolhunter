"""Rent one Vast GPU, run screening arms A, B and C, and retrieve each result."""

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
    BUDGET,
    DISK_GB,
    KEY,
    PREPARED,
    REMOTE_SETUP,
    ROOT,
    connect,
    destroy,
    vast_command,
)
from vast_resume import rent

from coolhunter_vision.screening import ARMS, summarize

MAX_RATE = 0.20
MAX_HOURS = 14
REMOTE = "/workspace/coolhunter"
CLEANED = (
    ROOT
    / "runs/diagnostics-full-validation/validation-shoe-duplicates-collapsed.masks.json"
)
QUERY = (
    "num_gpus=1 cpu_arch=amd64 gpu_arch=nvidia gpu_ram>=16 cpu_ram>=16 "
    "cpu_cores_effective>=4 disk_space>=32 reliability>=0.99 cuda_vers>=13.2 "
    "direct_port_count>=1 inet_down>=100 duration>=1 "
    "gpu_name in [RTX_5070_Ti,RTX_3090,RTX_4070S_Ti]"
)


def snapshot_command(prepared):
    return f"""
.venv/bin/python validation_snapshot.py --source {prepared} \
    --output clean-view --cleaned cleaned.masks.json
"""


SNAPSHOT = snapshot_command("data/prepared/modanet")

STATUS = f"""cd {REMOTE}
for arm in A B C; do
    [ -f screen/$arm.exit ] && echo "EXIT $arm $(cat screen/$arm.exit)"
    f=screen/$arm/train/results.csv
    [ -f $f ] && echo "EPOCHS $arm $(($(wc -l < $f) - 1))"
done
[ -f worker.exit ] && echo "WORKER $(cat worker.exit)"
tail -c 1500 run.log screen/*.log 2>/dev/null || true
"""


def arm_loop(arms):
    # A is the baseline: without it there is nothing to compare, so its failure ends the run.
    return f"""
mkdir -p screen
for arm in {" ".join(arms)}; do
    code=0
    .venv/bin/coolhunter-vision screen "$arm" --device 0 --data clean-view/dataset.yaml \
        --project screen --validation-truth cleaned.masks.json \
        --original-validation-truth data/prepared/modanet/val.masks.json \
        > "screen/$arm.log" 2>&1 || code=$?
    echo "$code" > "screen/$arm.exit"
    if [ "$arm" = A ] && [ "$code" != 0 ]; then exit "$code"; fi
done
"""


def choose_offer(
    offers,
    offer_id=None,
    *,
    gpu=None,
    country=None,
    hours=MAX_HOURS,
    budget=BUDGET,
    upload_gb=5,
):
    eligible = [
        item
        for item in offers
        if offer_id in (None, item["id"])
        and (gpu is None or item["gpu_name"] == gpu)
        and (country is None or str(item.get("geolocation", "")).endswith(country))
        and item["dph_total"] < MAX_RATE
        and item["duration"] >= hours * 3600
        and max(item["inet_down_cost"], item["inet_up_cost"]) <= 0.06
        and item["dlperf"] > 40
        and (
            hours * item["dph_total"]
            + 20 * item["inet_down_cost"]
            + upload_gb * item["inet_up_cost"]
        )
        < budget
    ]
    if not eligible:
        raise ValueError(
            f"no offer under ${MAX_RATE:.2f}/hr meets the host limits for "
            f"{hours} hours within ${budget:.2f}"
        )
    return max(
        eligible,
        key=lambda item: (
            item["dlperf"] / (item["dph_total"] + 2.7 * item["inet_down_cost"])
        ),
    )


def search(vast):
    offers = vast(
        "search",
        "offers",
        QUERY,
        "--on-demand",
        "--storage",
        DISK_GB,
        "--order",
        "dph_total",
        "--limit",
        100,
    )
    return offers["offers"] if isinstance(offers, dict) else offers


def acquire(
    find, rent_offer, wait_minutes, *, now=monotonic, pause=sleep, choose=choose_offer
):
    """Rent the first eligible offer, optionally waiting for one that stays listed long enough."""
    deadline = now() + wait_minutes * 60
    while True:
        try:
            offer = choose(find())
            return offer, rent_offer(offer["id"])
        except (ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
            if now() >= deadline:
                raise
            print(f"Still waiting for an offer: {str(exc)[:200]}", flush=True)
        pause(20)


def stage(bundle, prepared=PREPARED):
    weights = sorted(path.name for path in ROOT.glob("yolo11?-seg.pt"))
    subprocess.run(
        [
            "tar",
            "--no-xattrs",
            "--exclude=__pycache__",
            "--exclude=*.cache",
            "-cf",
            str(bundle),
            "-C",
            str(ROOT),
            "src",
            "README.md",
            "pyproject.toml",
            "uv.lock",
            ".python-version",
            str(prepared.relative_to(ROOT)),
            *weights,
        ],
        check=True,
        timeout=300,
        env={"COPYFILE_DISABLE": "1", "PATH": "/usr/bin:/bin"},
    )
    print(f"Staged {bundle.stat().st_size / 1e9:.2f} GB", flush=True)


def launch_command(root, worker, seconds):
    """Start the worker detached so a dropped SSH session cannot stop it."""
    supervisor = (
        f"timeout -k 30 {seconds} bash -c {shlex.quote(worker)}; "
        'printf "%s\\n" "$?" > worker.exit'
    )
    return f"cd {root} || exit 1; nohup bash -c {shlex.quote(supervisor)} >run.log 2>&1 </dev/null &"


def operate(vast, instance, output, bundle, deadline, arms=tuple(ARMS)):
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
        command([*scp, str(bundle), f"{target}:/workspace/coolhunter-input.tar"], 1800)
        command(
            [
                *ssh,
                (
                    f"tar -xf /workspace/coolhunter-input.tar -C {REMOTE}"
                    " && rm /workspace/coolhunter-input.tar"
                ),
            ],
            300,
        )
        command([*scp, str(CLEANED), f"{target}:{REMOTE}/cleaned.masks.json"], 180)
        command(
            [
                *scp,
                str(ROOT / "scripts/validation_snapshot.py"),
                f"{target}:{REMOTE}/validation_snapshot.py",
            ],
            60,
        )
        seconds = int(deadline - monotonic() - 10 * 60)
        worker = REMOTE_SETUP + SNAPSHOT + arm_loop(arms)
        command([*ssh, launch_command(REMOTE, worker, seconds)], 45)
        print(f"Remote screen launched on instance {instance}", flush=True)

        fetched, epochs, failures = set(), {}, 0
        while monotonic() < deadline - 240:
            sleep(60)
            try:
                status = command([*ssh, STATUS], 45, capture=True).decode(
                    errors="replace"
                )
                (output / "progress.log").write_text(status)
                exits, worker_code = {}, None
                for line in status.splitlines():
                    fields = line.split()
                    if len(fields) == 3 and fields[0] == "EPOCHS" and fields[1] in ARMS:
                        if int(fields[2]) > epochs.get(fields[1], 0):
                            epochs[fields[1]] = int(fields[2])
                            print(
                                f"{time():.0f} arm {fields[1]} finished epoch {fields[2]}",
                                flush=True,
                            )
                    elif len(fields) == 3 and fields[0] == "EXIT" and fields[1] in ARMS:
                        exits[fields[1]] = int(fields[2])
                    elif len(fields) == 2 and fields[0] == "WORKER":
                        worker_code = int(fields[1])
                for arm in sorted(exits.keys() - fetched):
                    fetch(command, ssh, scp, target, output, arm)
                    fetched.add(arm)
                    print(f"Copied arm {arm} (exit status {exits[arm]})", flush=True)
                failures = 0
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
                            f"remote screen ended with status {worker_code}"
                        )
                    return
            except (
                subprocess.SubprocessError,
                ValueError,
                OSError,
                tarfile.TarError,
            ) as exc:
                failures += 1
                print(f"Remote polling will retry: {exc}", flush=True)
                if failures >= 20:
                    raise RuntimeError("lost contact with the instance") from exc
        raise RuntimeError(f"screen reached the {MAX_HOURS}-hour limit")


def fetch(command, ssh, scp, target, output, arm):
    paths = f"screen/{arm}.log screen/{arm}.exit"
    command(
        [
            *ssh,
            (
                f"cd {REMOTE} && tar -cf /workspace/arm-{arm}.tar {paths} "
                f"$([ -d screen/{arm} ] && echo screen/{arm})"
            ),
        ],
        180,
    )
    archive_path = output / f"arm-{arm}.tar"
    command([*scp, f"{target}:/workspace/arm-{arm}.tar", str(archive_path)], 600)
    with tarfile.open(archive_path) as archive:
        archive.extractall(output, filter="data")
    archive_path.unlink()


def collect(outputs):
    """Gather arm reports across output directories, requiring identical validation labels."""
    reports = {}
    for output in outputs:
        for arm in ARMS:
            path = output / f"screen/{arm}/train/validation/metrics.json"
            if path.is_file():
                reports[arm] = json.loads(path.read_bytes())
    if len({row.get("ground_truth_sha256") for row in reports.values()}) > 1:
        raise ValueError("arms were scored on different ground truth")
    return reports


def report(output, others=()):
    reports = collect([output, *others])
    if "A" not in reports:
        print("No baseline result, so there is no comparison", flush=True)
        return
    rows = summarize(reports)
    (output / "comparison.json").write_text(json.dumps(rows, indent=2) + "\n")
    for row in rows:
        print(
            f"{row['arm']}: mAP50-95 {row['mask_map50_95']:.2%} ({row['delta_points']:+.2f}) | "
            f"mAP75 {row['mask_map75']:.2%} ({row['delta75_points']:+.2f}) | "
            f"passes: {row['passes']}",
            flush=True,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="output directory (required to rent)")
    parser.add_argument(
        "--arms",
        nargs="+",
        choices=sorted(ARMS),
        default=sorted(ARMS),
        help="arms to run on this machine",
    )
    parser.add_argument(
        "--offer", type=int, help="rent this offer, if it meets the limits"
    )
    parser.add_argument("--gpu", help='only rent this GPU model, such as "RTX 5070 Ti"')
    parser.add_argument("--country", help="only rent in this two-letter country code")
    parser.add_argument(
        "--wait",
        type=int,
        default=0,
        help="minutes to wait, after packaging, for an eligible offer",
    )
    parser.add_argument(
        "--combine",
        type=Path,
        nargs="+",
        help="compare results already saved in these directories",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="show the offer without renting"
    )
    args = parser.parse_args()
    if args.combine:
        report(args.combine[0], args.combine[1:])
        return
    vast = vast_command()
    if args.dry_run:
        offer = choose_offer(
            search(vast), args.offer, gpu=args.gpu, country=args.country
        )
        print(
            json.dumps(
                {
                    key: offer.get(key)
                    for key in (
                        "id",
                        "gpu_name",
                        "dph_total",
                        "dlperf",
                        "gpu_ram",
                        "cpu_cores_effective",
                        "inet_down",
                        "inet_down_cost",
                        "reliability2",
                        "duration",
                        "geolocation",
                    )
                },
                indent=2,
            )
        )
        return
    if not args.out:
        parser.error("--out is required to rent")
    if not CLEANED.is_file() or not KEY.is_file():
        parser.error("cleaned validation masks and the Vast SSH key must exist")
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory() as directory:
        bundle = Path(directory) / "input.tar"
        stage(bundle)

        def listed():
            # Apply the requested filters here so waiting only considers matching offers.
            return [
                row
                for row in search(vast)
                if args.offer in (None, row["id"])
                and args.gpu in (None, row["gpu_name"])
                and (
                    args.country is None
                    or str(row.get("geolocation", "")).endswith(args.country)
                )
            ]

        offer, instance = acquire(
            listed, lambda ident: rent(vast, ident, output.name), args.wait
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
                    },
                    indent=2,
                )
            )
            print(
                f"Rented {offer['gpu_name']} offer {offer['id']} as instance {instance} "
                f"at ${offer['dph_total']:.4f}/hr",
                flush=True,
            )
            operate(vast, instance, output, bundle, start + MAX_HOURS * 3600, args.arms)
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
            report(output)


if __name__ == "__main__":

    def interrupted(signum, _frame):
        raise KeyboardInterrupt(f"signal {signum}")

    signal.signal(signal.SIGTERM, interrupted)
    main()
