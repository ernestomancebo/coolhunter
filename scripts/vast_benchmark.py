"""Run a one-epoch CUDA benchmark on a short-lived Vast instance."""

import argparse
import csv
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep, time
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
PREPARED = ROOT / "data/prepared/modanet"
DISK_GB = 32
MAX_RATE = 0.20
BUDGET = 5
DEADLINE_SECONDS = 48 * 60
BASE_IMAGE = "vastai/base-image:@vastai-automatic-tag"
KEY = Path("~/.ssh/id_vast_ai").expanduser()
DEFAULT_CHECKPOINT = ROOT / "runs/train/weights/last.pt"

# A rented host's route to PyPI can stall (a 400 MB CUDA wheel timed out once), so allow slow downloads
# and try the install three times before giving up.
UV_SYNC = """
export UV_HTTP_TIMEOUT=300
for attempt in 1 2 3; do
    uv sync --locked --no-dev && break
    [ "$attempt" = 3 ] && exit 1
    echo "uv sync failed (attempt $attempt); retrying" >&2
    sleep 20
done
"""


def setup_command(prepared="data/prepared/modanet"):
    return f"""
set -eu
cd /workspace/coolhunter
sed -i 's|^path: .*|path: /workspace/coolhunter/{prepared}|' {prepared}/dataset.yaml
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/0.13.1/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
{UV_SYNC}
if ! .venv/bin/python -c 'import cv2'; then
    apt-get update -qq
    apt-get install -y -qq libgl1 libglib2.0-0t64
fi
.venv/bin/python -c 'import torch; assert torch.cuda.is_available(); print(torch.__version__, torch.version.cuda, torch.cuda.get_device_name(0), flush=True); torch.ones(1, device="cuda")'
"""


REMOTE_SETUP = setup_command()

REMOTE_RUN = (
    REMOTE_SETUP
    + """
.venv/bin/coolhunter-vision train --resume input/last.pt --device 0 \
    --save-dir /workspace/coolhunter/benchmark --benchmark-epochs 1
"""
)


def vast_command():
    contents = (ROOT / ".env").read_text()
    match = re.search(
        r"^\s*(?:export\s+)?VAST_AI_API_KEY\s*=\s*(.+)$", contents, re.MULTILINE
    )
    if not match:
        raise ValueError("VAST_AI_API_KEY missing from .env")
    (key,) = shlex.split(match[1], comments=True)

    def run(*args, raw=True):
        command = ["vastai", *map(str, args), "--retry", "1"]
        if raw:
            command.append("--raw")
        result = subprocess.run(
            command,
            check=False,
            env={**os.environ, "VAST_API_KEY": key},
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode:
            error = (result.stderr or result.stdout).replace(key, "[redacted]")
            raise RuntimeError(error[-1500:].strip())
        return json.loads(result.stdout) if raw else result.stdout.strip()

    return run


def find_offer(vast):
    query = (
        "num_gpus=1 cpu_arch=amd64 gpu_arch=nvidia gpu_ram>=16 cpu_ram>=16 "
        "cpu_cores_effective>=4 disk_space>=32 reliability>=0.99 cuda_vers>=13.2 "
        "direct_port_count>=1 inet_down>=100 duration>=1 "
        "gpu_name in [RTX_5070_Ti,RTX_3090,RTX_4070S_Ti]"
    )
    offers = vast(
        "search",
        "offers",
        query,
        "--on-demand",
        "--storage",
        DISK_GB,
        "--order",
        "dph_total",
        "--limit",
        100,
    )
    if isinstance(offers, dict):
        offers = offers["offers"]
    eligible = [
        offer
        for offer in offers
        if offer["dph_total"] <= MAX_RATE
        and offer["duration"] >= DEADLINE_SECONDS
        and max(offer["inet_down_cost"], offer["inet_up_cost"]) <= 0.06
        and offer["dlperf"] > 40
        and (
            DEADLINE_SECONDS / 3600 * offer["dph_total"]
            + 20 * offer["inet_down_cost"]
            + offer["inet_up_cost"]
        )
        < BUDGET
    ]
    if not eligible:
        raise RuntimeError("no GPU offer meets the benchmark price and host limits")
    return max(
        eligible,
        key=lambda offer: (
            offer["dlperf"] / (offer["dph_total"] + 2.7 * offer["inet_down_cost"])
        ),
    )


def stage(bundle, temporary, source):
    import torch

    inputs = temporary / "input"
    inputs.mkdir()
    checkpoint = inputs / "last.pt"
    for _ in range(4):
        before = source.stat().st_mtime_ns
        shutil.copyfile(source, checkpoint)
        if (
            before == source.stat().st_mtime_ns
            and checkpoint.stat().st_size == source.stat().st_size
        ):
            break
        sleep(1)
    else:
        raise RuntimeError("could not take a stable checkpoint snapshot")
    state = torch.load(checkpoint, map_location="cpu", weights_only=False)
    epoch = state["epoch"] + 1
    if epoch < 1 or state["optimizer"] is None:
        raise RuntimeError("local checkpoint has no resume state")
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
            str(PREPARED.relative_to(ROOT)),
            "-C",
            str(temporary),
            "input/last.pt",
        ],
        check=True,
        timeout=180,
        env={**os.environ, "COPYFILE_DISABLE": "1"},
    )
    print(f"Staged {bundle.stat().st_size / 1e9:.2f} GB from epoch {epoch}", flush=True)
    return epoch


def connect(vast, instance, output, until):
    while monotonic() < until:
        try:
            url = urlparse(vast("ssh-url", instance, raw=False))
            if url.scheme != "ssh" or not url.hostname or not url.port:
                raise ValueError("SSH endpoint not ready")
            options = [
                "-i",
                str(KEY),
                "-o",
                "IdentitiesOnly=yes",
                "-o",
                "BatchMode=yes",
                "-o",
                "StrictHostKeyChecking=accept-new",
                "-o",
                f"UserKnownHostsFile={output / 'known_hosts'}",
                "-o",
                "ConnectTimeout=8",
                "-o",
                "ServerAliveInterval=20",
                "-o",
                "ServerAliveCountMax=3",
            ]
            target = f"{url.username or 'root'}@{url.hostname}"
            ssh = ["ssh", *options, "-p", str(url.port), target]
            probe = subprocess.run(
                [*ssh, "true"], check=False, capture_output=True, timeout=12
            )
            if probe.returncode == 0:
                return ssh, ["scp", "-O", *options, "-P", str(url.port)], target
        except RuntimeError, ValueError, subprocess.TimeoutExpired:
            pass
        sleep(8)
    raise RuntimeError("SSH did not become available within 12 minutes")


def destroy(vast, instance):
    for _ in range(3):
        try:
            instances = vast("show", "instances")
            if not any(row["id"] == instance for row in instances):
                return
            vast("destroy", "instance", instance, "--yes", raw=False)
        except RuntimeError, subprocess.TimeoutExpired:
            pass
        sleep(3)
    if any(row["id"] == instance for row in vast("show", "instances")):
        raise RuntimeError(f"could not confirm destruction of Vast instance {instance}")


def run_benchmark(source, reuse=None):
    key_public = KEY.with_suffix(".pub")
    if not KEY.is_file() or not key_public.is_file():
        raise FileNotFoundError("Vast SSH key pair missing")
    output = reuse or ROOT / "runs" / f"vast-benchmark-{int(time())}"
    output.mkdir(parents=True, exist_ok=reuse is not None)
    vast = vast_command()
    previous = json.loads((output / "instance.json").read_bytes()) if reuse else None
    with TemporaryDirectory() as directory:
        temp = Path(directory)
        bundle = temp / "input.tar"
        try:
            epoch = stage(bundle, temp, source)
        except OSError, RuntimeError, subprocess.SubprocessError, KeyboardInterrupt:
            if previous:
                destroy(vast, previous["instance"])
            raise
        label = output.name
        instance = previous["instance"] if previous else None
        if previous:
            offer = {"id": previous["offer"], "gpu_name": previous["gpu"]}
            rate = previous["hourly"]
            started = monotonic() - (
                time() - (output / "instance.json").stat().st_mtime
            )
        else:
            offer = find_offer(vast)
            rate = offer["dph_total"]
            print(
                f"Renting {offer['gpu_name']} offer {offer['id']} in {offer['geolocation']} "
                f"at ${rate:.4f}/hr including disk",
                flush=True,
            )
            started = monotonic()
        until = started + DEADLINE_SECONDS

        def remaining(cap):
            return max(1, min(cap, until - monotonic()))

        if not instance:
            try:
                allocation = vast(
                    "create",
                    "instance",
                    offer["id"],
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
            except RuntimeError, subprocess.TimeoutExpired:
                instances = vast("show", "instances")
                for item in instances:
                    if item.get("label") == label:
                        destroy(vast, item["id"])
                raise
            if not allocation.get("success") or not allocation.get("new_contract"):
                raise RuntimeError(f"Vast declined offer {offer['id']}")
            instance = allocation["new_contract"]
        try:
            (output / "instance.json").write_text(
                json.dumps(
                    {
                        "instance": instance,
                        "offer": offer["id"],
                        "gpu": offer["gpu_name"],
                        "hourly": rate,
                        "resuming_after_epoch": epoch,
                        "budget": BUDGET,
                    },
                    indent=2,
                )
            )
            print(f"Instance {instance}. Logs in {output}", flush=True)
            with (output / "benchmark.log").open("wb") as log:
                try:
                    vast("attach", "ssh", instance, key_public, raw=False)
                except RuntimeError as exc:
                    log.write(f"SSH attach response: {exc}\n".encode())
                    log.flush()
                ssh, scp, target = connect(
                    vast, instance, output, min(until, started + 720)
                )

                def command(argv, limit):
                    subprocess.run(
                        argv,
                        check=True,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        timeout=remaining(limit),
                    )

                command([*ssh, "mkdir -p /workspace/coolhunter"], 30)
                command(
                    [*scp, str(bundle), f"{target}:/workspace/coolhunter-input.tar"],
                    900,
                )
                command(
                    [
                        *ssh,
                        (
                            "tar -xf /workspace/coolhunter-input.tar -C /workspace/coolhunter && "
                            "rm /workspace/coolhunter-input.tar"
                        ),
                    ],
                    240,
                )
                command([*ssh, REMOTE_RUN], DEADLINE_SECONDS - 180)
                command(
                    [
                        *ssh,
                        (
                            "tar -cf /workspace/coolhunter-results.tar "
                            "-C /workspace/coolhunter benchmark"
                        ),
                    ],
                    60,
                )
                command(
                    [
                        *scp,
                        f"{target}:/workspace/coolhunter-results.tar",
                        str(output / "results.tar"),
                    ],
                    120,
                )
                with tarfile.open(output / "results.tar") as archive:
                    archive.extractall(output, filter="data")
        finally:
            destroy(vast, instance)
            elapsed = monotonic() - started
            (output / "billing-estimate.json").write_text(
                json.dumps(
                    {
                        "instance": instance,
                        "elapsed_seconds_to_destroy": elapsed,
                        "compute_and_disk_usd": elapsed * rate / 3600,
                    },
                    indent=2,
                )
            )
            print(f"Destroyed instance {instance}", flush=True)

        training = json.loads((output / "benchmark/training.json").read_bytes())
        with (output / "benchmark/results.csv").open() as results:
            rows = list(csv.DictReader(results))
        if len(rows) != 1 or training["completed_epoch"] != epoch + 1:
            raise RuntimeError("benchmark did not complete exactly one resumed epoch")
        result = rows[0]
        print(
            f"Epoch {result['epoch']} | {training['seconds']:.1f}s | "
            f"mask mAP50–95 {float(result['metrics/mAP50-95(M)']):.2%} | "
            f"batch {training['batch']} | outputs {output}",
            flush=True,
        )


if __name__ == "__main__":

    def interrupted(signum, _frame):
        raise KeyboardInterrupt(f"signal {signum}")

    signal.signal(signal.SIGTERM, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, default=DEFAULT_CHECKPOINT)
    parser.add_argument(
        "--reuse",
        type=Path,
        help="continue provisioning the instance recorded in this output directory",
    )
    args = parser.parse_args()
    run_benchmark(args.checkpoint, args.reuse)
