"""Download a file from a rented Vast machine over several SSH connections at once.

Some hosts throttle each connection (one test saw about 20 KB/s per connection but 316 KB/s over 8), so a
61 MB checkpoint over a single `scp` can take an hour. This splits the file into chunks, fetches them in
parallel, retries a chunk that drops, and checks the SHA-256 of the result before the file is put in place.
"""

import argparse
import shlex
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

WORK_DIR = "/workspace/pull"
MIN_CHUNK = 1 << 20
RETRYABLE = (RuntimeError, OSError, subprocess.SubprocessError)


def plan_chunks(size, streams, min_chunk=MIN_CHUNK):
    """(offset, length) pieces that cover the file exactly once, at most `streams` of them, none tiny."""
    count = max(1, min(streams, size // min_chunk))
    base = size // count
    return [
        (index * base, base if index < count - 1 else size - base * (count - 1))
        for index in range(count)
    ]


def pull(run, remote_path, destination, *, streams=16, attempts=3, work_dir=WORK_DIR):
    """Fetch `remote_path` into `destination`; `run(command)` executes a shell command there, returns stdout bytes.

    The file is first copied to a stable name on the machine, so it cannot change while the chunks are being
    downloaded. This does not protect against a checkpoint that a running `torch.save` is rewriting at the moment
    of the copy; copy only a finished file. The destination is only replaced after the checksum matches, and the
    snapshot on the machine is removed after a successful pull.
    """
    snapshot = shlex.quote(f"{work_dir}/{Path(remote_path).name}")
    size, expected = (
        run(
            f"mkdir -p {shlex.quote(work_dir)} && cp -f {shlex.quote(remote_path)} {snapshot}"
            f" && stat -c %s {snapshot} && sha256sum {snapshot} | cut -d' ' -f1"
        )
        .decode()
        .split()[:2]
    )

    def fetch(piece):
        offset, length = piece
        problem = None
        for _ in range(attempts):
            try:
                data = run(
                    f"dd if={snapshot} iflag=skip_bytes,count_bytes skip={offset} count={length}"
                    " bs=1M status=none"
                )
            except RETRYABLE as error:
                problem = error
                continue
            if len(data) == length:
                return data
            problem = RuntimeError(
                f"short chunk at {offset}: got {len(data)} of {length} bytes"
            )
        raise problem

    chunks = plan_chunks(int(size), streams)
    with ThreadPoolExecutor(max_workers=len(chunks)) as pool:
        content = b"".join(pool.map(fetch, chunks))
    digest = sha256(content).hexdigest()
    if digest != expected:
        raise ValueError(
            f"checksum mismatch for {remote_path}: expected {expected}, got {digest}"
        )
    partial = destination.with_name(destination.name + ".partial")
    partial.write_bytes(content)
    partial.replace(destination)
    try:
        run(f"rm -f {snapshot}")
    except RETRYABLE:
        pass  # the pull succeeded; a leftover snapshot only costs disk space
    return digest


def main():
    from vast_benchmark import KEY, vast_command

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance", type=int, required=True)
    parser.add_argument(
        "--remote", required=True, help="path of the file on the machine"
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--known-hosts", type=Path, required=True)
    parser.add_argument("--streams", type=int, default=16)
    args = parser.parse_args()
    machine = next(
        item
        for item in vast_command()("show", "instances")
        if item["id"] == args.instance
    )
    port = machine["ports"]["22/tcp"][0]["HostPort"]
    ssh = [
        "ssh",
        "-i",
        str(KEY),
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=accept-new",
        "-o",
        f"UserKnownHostsFile={args.known_hosts}",
        "-o",
        "ConnectTimeout=8",
        "-p",
        str(port),
        f"root@{machine['public_ipaddr']}",
    ]

    def run(command):
        done = subprocess.run(
            [*ssh, command], capture_output=True, timeout=180, check=False
        )
        if done.returncode:
            raise RuntimeError(done.stderr.decode(errors="replace")[-300:])
        return done.stdout

    digest = pull(run, args.remote, args.out, streams=args.streams)
    print(f"{args.out}: {args.out.stat().st_size} bytes, sha256 {digest}")


if __name__ == "__main__":
    sys.exit(main())
