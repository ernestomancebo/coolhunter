"""Rent one Vast GPU for the full 960 px run, keeping a resumable checkpoint on this computer."""

import argparse
import json
import shutil
import signal
import subprocess
import tarfile
from functools import partial
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep, time

from vast_benchmark import (
    KEY,
    PREPARED,
    ROOT,
    connect,
    destroy,
    setup_command,
    vast_command,
)
from vast_resume import rent
from vast_screen import (
    CLEANED,
    REMOTE,
    acquire,
    choose_offer,
    launch_command,
    search,
    snapshot_command,
    stage,
)

from coolhunter_vision.screening import ARMS

ARM = "C"
EPOCHS, PATIENCE, BATCH = 100, 20, 8
IMGSZ = int(ARMS[ARM][ARMS[ARM].index("--imgsz") + 1])
MAX_HOURS = 36
FINISH_HOURS = 0.5  # final validation and copying the results back
LOST_CONTACT_SECONDS = 60 * 60
# One checkpoint of about 61 MB per epoch, plus the final results.
UPLOAD_GB = 8

STATUS = f"""cd {REMOTE}
[ -f worker.exit ] && echo "WORKER $(cat worker.exit)"
d=full/train
if [ -f $d/resume.epoch ]; then
    echo "CHECKPOINT $(cat $d/resume.epoch)"
    echo "RESUME_SHA $(sha256sum $d/resume.pt | cut -d' ' -f1)"
    echo "BEST_SHA $(sha256sum $d/weights/best.pt | cut -d' ' -f1)"
fi
[ -f $d/results.csv ] && tail -n +2 $d/results.csv | awk -F, '{{print "TIME", $1, $2}}'
echo LOG
tail -c 2500 run.log 2>/dev/null || true
"""


def train_command(resume, dataset="data/prepared/modanet", close_mosaic=None):
    """Arm C's model and resolution on all the data, or the rest of an interrupted run."""
    shared = (
        "--device 0 --data clean-view/dataset.yaml --validation-truth cleaned.masks.json "
        f"--original-validation-truth {dataset}/val.masks.json --sync-checkpoint"
    )
    if resume:
        extra = f" --close-mosaic {close_mosaic}" if close_mosaic is not None else ""
        return (
            f".venv/bin/coolhunter-vision train --resume input/last.pt "
            f"--save-dir {REMOTE}/full/train {shared}{extra}"
        )
    return (
        f".venv/bin/coolhunter-vision train {' '.join(ARMS[ARM])} --batch {BATCH} "
        f"--epochs {EPOCHS} --patience {PATIENCE} --project full {shared}"
    )


def check_resume(path):
    """Return the completed epochs, refusing a checkpoint this launcher cannot continue."""
    import torch

    if not path.is_file():
        raise ValueError(f"missing checkpoint {path}")
    state = torch.load(path, map_location="cpu", weights_only=False)
    if state.get("optimizer") is None or state.get("epoch", -1) < 0:
        raise ValueError(
            f"cannot resume {path}: it is finished or has no optimizer state"
        )
    trained = state["train_args"]
    for key, expected in (("imgsz", IMGSZ), ("epochs", EPOCHS), ("fraction", 1.0)):
        if trained.get(key) != expected:
            raise ValueError(
                f"not this full run: {key} is {trained.get(key)}, not {expected}"
            )
    if not path.with_name("best.pt").is_file():
        raise ValueError(f"best.pt must be beside {path}")
    return state["epoch"] + 1


def digest(path):
    if not path.is_file():
        return None
    with path.open("rb") as stream:
        return sha256(stream.read()).hexdigest()


def sync_checkpoint(download, output, resume_sha, best_sha):
    """Copy a new checkpoint, replacing local files only with verified copies."""
    resume = output / "resume.partial"
    download("full/train/resume.pt", resume)
    if digest(resume) != resume_sha:
        raise ValueError("copied checkpoint does not match the remote one")
    if digest(output / "best.pt") != best_sha:
        best = output / "best.partial"
        if best_sha == resume_sha:
            shutil.copyfile(resume, best)
        else:
            download("full/train/weights/best.pt", best)
        if digest(best) != best_sha:
            raise ValueError("copied best weights do not match the remote ones")
        best.replace(output / "best.pt")
    resume.replace(output / "resume.pt")
    download("full/train/results.csv", output / "results.csv")


def projected_hours(times, elapsed_seconds, total_epochs=EPOCHS):
    """Estimate total rental hours from (epoch, training seconds) rows of this session."""
    if len(times) < 2:
        return None
    (first, started), (last, latest) = times[0], times[-1]
    pace = (latest - started) / (last - first)
    return (elapsed_seconds + (total_epochs - last) * pace) / 3600


def release(vast, instance, *, destroy=destroy, pause=sleep, attempts=60):
    """An instance bills until destroyed, so ride out a network outage."""
    for attempt in range(attempts):
        try:
            destroy(vast, instance)
            return
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
            error = exc
            print(
                f"Could not release instance {instance} yet: {str(exc)[:200]}",
                flush=True,
            )
            if attempt + 1 < attempts:
                pause(60)
    raise RuntimeError(
        f"INSTANCE {instance} MAY STILL BE BILLING. Run: "
        f"vastai destroy instance {instance}"
    ) from error


def operate(
    vast,
    instance,
    output,
    bundle,
    started,
    hours,
    source=None,
    completed=0,
    *,
    dataset="data/prepared/modanet",
    truth=CLEANED,
    close_mosaic=None,
):
    deadline = started + hours * 3600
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

        def upload(path, name, seconds):
            command([*scp, str(path), f"{target}:{REMOTE}/{name}"], seconds)

        def download(name, destination):
            command([*scp, f"{target}:{REMOTE}/{name}", str(destination)], 900)

        command([*ssh, f"mkdir -p {REMOTE}/input {REMOTE}/full"], 30)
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
        upload(truth, "cleaned.masks.json", 180)
        upload(ROOT / "scripts/validation_snapshot.py", "validation_snapshot.py", 60)
        if source:
            command([*ssh, f"mkdir -p {REMOTE}/full/train/weights"], 30)
            upload(source, "input/last.pt", 900)
            upload(source.with_name("best.pt"), "full/train/weights/best.pt", 900)
            if source.with_name("results.csv").is_file():
                upload(source.with_name("results.csv"), "full/train/results.csv", 60)
        seconds = int(deadline - monotonic() - 10 * 60)
        worker = (
            setup_command(dataset)
            + snapshot_command(dataset)
            + train_command(
                resume=bool(source), dataset=dataset, close_mosaic=close_mosaic
            )
            + "\n"
        )
        command([*ssh, launch_command(REMOTE, worker, seconds)], 45)
        print(f"Remote training launched on instance {instance}", flush=True)

        copied, answered = completed, monotonic()
        while monotonic() < deadline - 240:
            sleep(60)
            try:
                status = command([*ssh, STATUS], 90, capture=True).decode(
                    errors="replace"
                )
                (output / "progress.log").write_text(status)
                fields, times = {}, []
                for line in status.split("\nLOG\n")[0].splitlines():
                    words = line.split()
                    if len(words) == 3 and words[0] == "TIME":
                        if int(words[1]) > completed:
                            times.append((int(words[1]), float(words[2])))
                    elif len(words) == 2:
                        fields[words[0]] = words[1]
                epoch = int(fields.get("CHECKPOINT", 0))
                if epoch > copied:
                    sync_checkpoint(
                        download, output, fields["RESUME_SHA"], fields["BEST_SHA"]
                    )
                    (output / "resume.epoch").write_text(f"{epoch}\n")
                    copied = epoch
                    estimate = projected_hours(times, monotonic() - started)
                    note = (
                        ""
                        if estimate is None
                        else (
                            f"; all {EPOCHS} epochs would take about {estimate + FINISH_HOURS:.1f} "
                            f"of {hours} rented hours"
                        )
                    )
                    print(
                        f"{time():.0f} copied checkpoint for epoch {copied}{note}",
                        flush=True,
                    )
                answered = monotonic()
            except (subprocess.SubprocessError, ValueError, KeyError, OSError) as exc:
                print(f"Remote polling will retry: {exc}", flush=True)
                if monotonic() - answered > LOST_CONTACT_SECONDS:
                    raise RuntimeError("no successful poll for an hour") from exc
                continue
            if "WORKER" in fields:
                if epoch > copied:
                    continue
                fetch_results(command, ssh, scp, target, output)
                if int(fields["WORKER"]) != 0:
                    raise RuntimeError(
                        f"remote training ended with status {fields['WORKER']}"
                    )
                return
            # Judge speed early, before much has been spent on a host that cannot finish.
            estimate = projected_hours(times, monotonic() - started)
            if (
                estimate is not None
                and 3 <= len(times) <= 5
                and estimate + FINISH_HOURS > hours
            ):
                raise RuntimeError(
                    f"host too slow: all {EPOCHS} epochs need about "
                    f"{estimate + FINISH_HOURS:.1f} hours, over the {hours}-hour limit"
                )
        raise RuntimeError(f"training reached the {hours}-hour limit")


def fetch_results(command, ssh, scp, target, output):
    # The unstripped resume checkpoint is already here; leave it out of the final archive.
    command(
        [
            *ssh,
            (
                f"cd {REMOTE} && tar --exclude=resume.pt -cf /workspace/full-results.tar "
                "run.log $([ -d full ] && echo full)"
            ),
        ],
        300,
    )
    archive_path = output / "full-results.tar"
    command([*scp, f"{target}:/workspace/full-results.tar", str(archive_path)], 1800)
    with tarfile.open(archive_path) as archive:
        archive.extractall(output, filter="data")
    archive_path.unlink()


def report(output):
    path = output / "full/train/validation/metrics.json"
    if path.is_file():
        row = json.loads(path.read_bytes())
        print(
            f"Final project score: mAP50-95 {row['mask_map50_95']:.2%} | "
            f"mAP50 {row['mask_map50']:.2%} | mAP75 {row['mask_map75']:.2%}",
            flush=True,
        )
    elif (output / "resume.pt").is_file():
        print(
            f"Not finished. Continue with: --resume {output / 'resume.pt'} --out NEW_DIRECTORY",
            flush=True,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out", type=Path, help="new output directory (required to rent)"
    )
    parser.add_argument(
        "--budget",
        type=float,
        required=True,
        help="refuse offers whose worst-case estimate reaches this many dollars",
    )
    parser.add_argument(
        "--max-hours", type=int, default=MAX_HOURS, help="rental time limit"
    )
    parser.add_argument(
        "--resume",
        type=Path,
        help="resume.pt from an earlier output directory, with best.pt beside it",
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
        "--close-mosaic",
        type=int,
        help="with --resume, turn mosaic off for the last N epochs of the schedule",
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=PREPARED,
        help="prepared dataset to train on, inside this repository",
    )
    parser.add_argument(
        "--validation-truth",
        type=Path,
        default=CLEANED,
        help="cleaned validation masks that match --dataset's classes",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="show the offer without renting"
    )
    args = parser.parse_args()
    if args.close_mosaic is not None and not args.resume:
        parser.error("--close-mosaic requires --resume")
    if args.close_mosaic is not None and args.close_mosaic < 1:
        parser.error("--close-mosaic must be a positive number of epochs")
    source = args.resume.resolve() if args.resume else None
    try:
        completed = check_resume(source) if source else 0
    except ValueError as exc:
        parser.error(str(exc))
    vast = vast_command()
    choose = partial(
        choose_offer,
        offer_id=args.offer,
        gpu=args.gpu,
        country=args.country,
        hours=args.max_hours,
        budget=args.budget,
        upload_gb=UPLOAD_GB,
    )
    if args.dry_run:
        try:
            offer = choose(search(vast))
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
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
                        "inet_up_cost",
                        "reliability2",
                        "duration",
                        "geolocation",
                    )
                },
                indent=2,
            )
        )
        worst = (
            args.max_hours * offer["dph_total"]
            + 20 * offer["inet_down_cost"]
            + UPLOAD_GB * offer["inet_up_cost"]
        )
        print(f"Worst-case estimate for {args.max_hours} hours: ${worst:.2f}")
        return
    if not args.out:
        parser.error("--out is required to rent")
    dataset = args.dataset.resolve()
    if not dataset.is_relative_to(ROOT) or not (dataset / "dataset.yaml").is_file():
        parser.error("--dataset must be a prepared dataset inside this repository")
    if not args.validation_truth.is_file() or not KEY.is_file():
        parser.error("cleaned validation masks and the Vast SSH key must exist")
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=False)
    if source:
        # Keep the new directory resumable even if this rental ends before its first epoch.
        shutil.copy2(source, output / "resume.pt")
        for name in ("best.pt", "results.csv"):
            if source.with_name(name).is_file():
                shutil.copy2(source.with_name(name), output / name)
        (output / "resume.epoch").write_text(f"{completed}\n")
    with TemporaryDirectory() as directory:
        bundle = Path(directory) / "input.tar"
        stage(bundle, dataset)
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
                        "limit_hours": args.max_hours,
                        "budget": args.budget,
                        "starting_epoch": completed + 1,
                        "dataset": str(dataset),
                        "close_mosaic": args.close_mosaic,
                    },
                    indent=2,
                )
            )
            print(
                f"Rented {offer['gpu_name']} offer {offer['id']} as instance {instance} "
                f"at ${offer['dph_total']:.4f}/hr",
                flush=True,
            )
            operate(
                vast,
                instance,
                output,
                bundle,
                start,
                args.max_hours,
                source,
                completed,
                dataset=str(dataset.relative_to(ROOT)),
                truth=args.validation_truth.resolve(),
                close_mosaic=args.close_mosaic,
            )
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
            report(output)


if __name__ == "__main__":

    def interrupted(signum, _frame):
        raise KeyboardInterrupt(f"signal {signum}")

    # SIGHUP arrives when the terminal closes; release the instance then too.
    for number in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, interrupted)
    main()
