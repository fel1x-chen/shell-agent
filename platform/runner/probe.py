"""Run as an ordinary Linux user: PYTHONPATH=src python3 platform/runner/probe.py"""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from shell_agent.sandbox import IsolationUnavailable, LinuxSandbox


LOG_COUNT = Path(__file__).resolve().parents[1] / "contracts/log-count.json"
GUEST = """
import errno
from pathlib import Path
import socket
import sys
import unittest

check = unittest.TestCase()
check.assertEqual(Path.cwd(), Path('/workspace'))
check.assertEqual(Path('project.txt').read_text(), 'support')
with check.assertRaises(OSError) as write:
    Path('app.log').write_bytes(b'changed')
check.assertEqual(write.exception.errno, errno.EROFS)
outside = Path(sys.argv[1])
with check.assertRaises(FileNotFoundError):
    outside.read_bytes()
outside.parent.mkdir()
outside.write_bytes(b'private scratch')
check.assertEqual(outside.read_bytes(), b'private scratch')
with check.assertRaises(PermissionError):
    socket.create_connection(('127.0.0.1', int(sys.argv[2])), timeout=1)
print('isolated')
"""


def run_isolated(workspace, command, backend=LinuxSandbox):
    sandbox = backend.prepare(workspace)
    with sandbox.launch(command) as (argv, fds):
        return subprocess.run(argv, pass_fds=fds, cwd="/", env={}, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, timeout=10, check=True).stdout


class IsolationProbe(unittest.TestCase):
    def test_snapshot_and_network(self):
        fixture = json.loads(LOG_COUNT.read_text(encoding="utf-8"))
        program, *args = fixture["argv"]
        awk = LinuxSandbox.resolve(program)
        with TemporaryDirectory(dir="/tmp") as directory, socket.socket() as listener:
            root = Path(directory)
            snapshot = root / "support"
            snapshot.mkdir()
            (snapshot / "project.txt").write_text("support")
            source = snapshot / "app.log"
            outside = root / "other-project.txt"
            outside.write_bytes(b"outside")
            self.assertTrue(fixture["cases"])
            for case in fixture["cases"]:
                original = case["input"].encode()
                source.write_bytes(original)
                output = run_isolated(snapshot, [awk, *args])
                self.assertEqual(output, f"{case['expected_count']}\n".encode(), case["id"])
                self.assertEqual(source.read_bytes(), original)
                print(awk, case["id"], output.decode().strip())

            listener.bind(("127.0.0.1", 0))
            listener.listen()
            with socket.create_connection(listener.getsockname(), timeout=1), listener.accept()[0]:
                pass
            command = ["/usr/bin/python3", "-I", "-c", GUEST, outside, listener.getsockname()[1]]
            self.assertEqual(run_isolated(snapshot, command), b"isolated\n")
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(outside.read_bytes(), b"outside")
            listener.setblocking(False)
            with self.assertRaises(BlockingIOError):
                listener.accept()
            print("Snapshot readable and unchanged, external marker hidden, private /tmp writable, TCP denied")

    def test_missing_launcher(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)

            @dataclass(frozen=True)
            class MissingLauncher(LinuxSandbox):
                launcher: Path = root / "missing-bwrap"

            marker = root / "started"
            with self.assertRaisesRegex(IsolationUnavailable, "Install Bubblewrap"):
                run_isolated(root, ["/usr/bin/touch", marker], MissingLauncher)
            self.assertFalse(marker.exists())
            print("Missing Bubblewrap rejected before launch")


if __name__ == "__main__":
    if sys.platform != "linux" or os.geteuid() == 0:
        raise SystemExit("Run the isolation probe as an unprivileged Linux user.")
    unittest.main()
