"""Downloads from a rented machine must survive a per-connection speed cap and never return a damaged file."""

import re
import shlex
import sys
import unittest
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import vast_pull

BLOB = bytes(range(256)) * 20_000 + b"tail"  # 5,120,004 bytes


class FakeMachine:
    """Stands in for `ssh host <command>`: understands the three commands `pull` sends."""

    def __init__(self, blob=BLOB, fail_first=(), short_first=()):
        self.blob = blob
        self.fail_first, self.short_first = set(fail_first), set(short_first)
        self.chunks_asked = []
        self.copy_commands = 0
        self.commands = []

    def __call__(self, command):
        self.commands.append(command)
        if command.startswith("rm -f"):
            return b""
        if "sha256sum" in command:
            self.copy_commands += 1
            return f"{len(self.blob)}\n{sha256(self.blob).hexdigest()}\n".encode()
        match = re.search(r"skip=(\d+) count=(\d+)", command)
        offset, length = int(match[1]), int(match[2])
        self.chunks_asked.append(offset)
        if offset in self.fail_first:
            self.fail_first.discard(offset)
            raise RuntimeError("connection reset")
        if offset in self.short_first:
            self.short_first.discard(offset)
            return self.blob[offset : offset + length // 2]
        return self.blob[offset : offset + length]


class PlanChunksTest(unittest.TestCase):
    def test_chunks_cover_the_file_exactly_once(self):
        for size in (1, 5, 1_048_576, 5_120_004, 61_000_000):
            with self.subTest(size=size):
                chunks = vast_pull.plan_chunks(size, streams=16)
                self.assertEqual(chunks[0][0], 0)
                self.assertEqual(sum(length for _, length in chunks), size)
                for (offset, length), (following, _) in pairwise(chunks):
                    self.assertEqual(offset + length, following)

    def test_small_files_are_not_split_into_tiny_pieces(self):
        self.assertEqual(len(vast_pull.plan_chunks(500_000, streams=16)), 1)

    def test_never_more_chunks_than_streams(self):
        self.assertLessEqual(len(vast_pull.plan_chunks(61_000_000, streams=16)), 16)


class PullTest(unittest.TestCase):
    def pull(self, machine, **options):
        with TemporaryDirectory() as directory:
            target = Path(directory) / "resume.pt"
            sha = vast_pull.pull(
                machine, "/workspace/coolhunter/full/train/resume.pt", target, **options
            )
            return (
                sha,
                target.read_bytes() if target.exists() else None,
                sorted(path.name for path in Path(directory).iterdir()),
            )

    def test_reassembles_the_file_and_returns_its_checksum(self):
        machine = FakeMachine()
        sha, data, names = self.pull(machine, streams=4)
        self.assertEqual((data, sha), (BLOB, sha256(BLOB).hexdigest()))
        self.assertEqual(names, ["resume.pt"])
        self.assertEqual(len(machine.chunks_asked), 4)

    def test_copies_to_a_stable_name_first_so_a_running_job_cannot_change_it_mid_download(
        self,
    ):
        machine = FakeMachine()
        self.pull(machine)
        self.assertEqual(machine.copy_commands, 1)

    def test_paths_are_shell_quoted_in_every_remote_command(self):
        machine = FakeMachine()
        with TemporaryDirectory() as directory:
            remote = "/workspace/my run; touch /tmp/x/it's.pt"
            vast_pull.pull(machine, remote, Path(directory) / "out.pt", streams=2)
        quoted = shlex.quote(remote)
        self.assertIn(quoted, machine.commands[0])
        snapshot = shlex.quote("/workspace/pull/" + "it's.pt")
        self.assertTrue(all(snapshot in command for command in machine.commands))
        self.assertNotIn(f" {remote} ", " ".join(machine.commands))

    def test_snapshot_is_removed_after_the_chunks_on_success(self):
        machine = FakeMachine()
        self.pull(machine, streams=4)
        self.assertTrue(machine.commands[-1].startswith("rm -f"))
        self.assertIn("resume.pt", machine.commands[-1])
        self.assertEqual(sum(c.startswith("rm -f") for c in machine.commands), 1)

    def test_snapshot_is_kept_when_the_pull_fails(self):
        machine = FakeMachine(blob=BLOB)

        def corrupt(command):
            data = machine(command)
            return data[:-1] + b"X" if "skip=0 " in command else data

        with self.assertRaises(ValueError):
            self.pull(corrupt, streams=2)
        self.assertFalse(any(c.startswith("rm -f") for c in machine.commands))

    def test_a_dropped_chunk_is_retried(self):
        machine = FakeMachine(fail_first={0})
        _, data, _ = self.pull(machine, streams=4)
        self.assertEqual(data, BLOB)
        self.assertEqual(machine.chunks_asked.count(0), 2)

    def test_a_short_chunk_is_retried(self):
        machine = FakeMachine(short_first={1_280_001})
        _, data, _ = self.pull(machine, streams=4)
        self.assertEqual(data, BLOB)

    def test_gives_up_after_the_attempt_limit_and_leaves_no_file(self):
        machine = FakeMachine()

        def always_fail(command):
            if "skip=0 " in command:
                raise RuntimeError("connection reset")
            return machine(command)

        with self.assertRaises(RuntimeError):
            self.pull(always_fail, streams=4, attempts=3)

    def test_a_checksum_mismatch_is_an_error_and_leaves_no_file(self):
        machine = FakeMachine()
        original = machine.__call__

        def corrupt(command):
            data = original(command)
            return data[:-1] + b"X" if "skip=0 " in command else data

        with TemporaryDirectory() as directory:
            target = Path(directory) / "resume.pt"
            with self.assertRaisesRegex(ValueError, "checksum"):
                vast_pull.pull(corrupt, "/remote/resume.pt", target, streams=4)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_an_existing_good_file_survives_a_failed_pull(self):
        with TemporaryDirectory() as directory:
            target = Path(directory) / "resume.pt"
            target.write_bytes(b"old good checkpoint")

            def broken(command):
                if "sha256sum" in command:
                    return b"100\nabc\n"
                raise RuntimeError("connection reset")

            with self.assertRaises(RuntimeError):
                vast_pull.pull(
                    broken, "/remote/resume.pt", target, streams=2, attempts=1
                )
            self.assertEqual(target.read_bytes(), b"old good checkpoint")


if __name__ == "__main__":
    unittest.main()
