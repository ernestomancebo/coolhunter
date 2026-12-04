"""Stop a Vast training run once validation has stopped improving, then make sure the machine is gone."""

import argparse
import csv
import os
import signal
import subprocess
import sys
from itertools import pairwise
from pathlib import Path
from time import sleep

from vast_benchmark import vast_command
from vast_full import release

METRIC = "metrics/mAP50-95(M)"


def plateau(values, window=5, threshold=0.01):
    """True when each of the last `window` epochs gained at most `threshold` points."""
    if len(values) < window + 1:
        return False
    recent = values[-(window + 1) :]
    return all(
        later - earlier <= threshold + 1e-9 for earlier, later in pairwise(recent)
    )


def watch(
    read,
    *,
    terminate,
    launcher_running,
    instance_exists,
    destroy,
    pause=sleep,
    poll=60,
    wait_for_launcher=900,
    window=5,
    threshold=0.01,
):
    while True:
        if plateau(read(), window, threshold):
            terminate()
            waited = 0
            while launcher_running() and waited < wait_for_launcher:
                pause(poll)
                waited += poll
            if instance_exists():
                destroy()
                if instance_exists():
                    raise RuntimeError("the instance still exists after destroy")
            return
        pause(poll)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--results",
        type=Path,
        required=True,
        help="results.csv copied back by the launcher",
    )
    parser.add_argument(
        "--launcher",
        required=True,
        help="command-line text that identifies the launcher's Python process",
    )
    parser.add_argument("--instance", type=int, required=True)
    parser.add_argument("--window", type=int, default=5)
    parser.add_argument(
        "--threshold", type=float, default=0.01, help="points of mask mAP50-95"
    )
    args = parser.parse_args()
    vast = vast_command()

    def read():
        with args.results.open(newline="") as handle:
            rows = [
                {key.strip(): value for key, value in row.items()}
                for row in csv.DictReader(handle)
            ]
        values = [100 * float(row[METRIC]) for row in rows]
        print(
            f"epochs {len(values)}, latest {values[-1]:.2f}"
            if values
            else "no epochs yet",
            flush=True,
        )
        return values

    def pids():
        found = subprocess.run(
            ["pgrep", "-f", args.launcher], capture_output=True, text=True, check=False
        )
        return [int(pid) for pid in found.stdout.split() if int(pid) != os.getpid()]

    def terminate():
        print("Plateau reached: stopping the launcher", flush=True)
        for pid in pids():
            os.kill(pid, signal.SIGTERM)

    def instance_exists():
        return any(item["id"] == args.instance for item in vast("show", "instances"))

    watch(
        read,
        terminate=terminate,
        launcher_running=lambda: bool(pids()),
        instance_exists=instance_exists,
        destroy=lambda: release(vast, args.instance),
        window=args.window,
        threshold=args.threshold,
    )
    print(
        f"Stopped. Instance {args.instance} is gone: {not instance_exists()}",
        flush=True,
    )


if __name__ == "__main__":
    sys.exit(main())
