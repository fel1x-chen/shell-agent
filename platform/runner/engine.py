"""Prepare and run the P2 read-only Linux job on the assigned worker."""
from base64 import b64encode
from collections.abc import Callable
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
from selectors import DefaultSelector, EVENT_READ
import signal
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from shell_agent.sandbox import LinuxSandbox
import review


TIMEOUT = 10
STREAM_LIMIT = 8192
SNAPSHOT_LIMIT = 1024 * 1024
LIMITS = ("--cpu=5:5", "--as=134217728:134217728", "--nproc=32:32",
          "--fsize=1048576:1048576", "--core=0:0")
LOG_COUNT = Path(__file__).resolve().parents[1] / "contracts/log-count.json"
EXPECTED = {
    sha256(case["input"].encode()).hexdigest(): f"{case['expected_count']}\n".encode()
    for case in json.loads(LOG_COUNT.read_text(encoding="utf-8"))["cases"]
}


def _program(name: str) -> Path:
    requested = Path(name)
    if requested.parent != Path("/usr/bin") or str(requested) != name:
        raise ValueError("Expected a /usr/bin executable")
    path = LinuxSandbox.resolve(name)
    info = path.stat()
    if (path.parent != Path("/usr/bin") or info.st_uid != 0 or info.st_mode & 0o022
            or os.access(path, os.W_OK)):
        raise ValueError("Expected a trusted system executable")
    return path


def _spec(job: dict, argv: list[str]) -> dict:
    if sys.platform != "linux" or os.geteuid() == 0:
        raise ValueError("Run the worker as an unprivileged Linux user")
    if (job["project_id"] != "support" or job["runner_id"] != "linux-01"
            or job["policy_version"] != "p2" or job["timeout_seconds"] != TIMEOUT):
        raise ValueError("Unsupported assignment or policy")
    name, *args = argv
    program = _program(name)
    script = None
    if program.name == "bash" and args[:1] == ["-c"]:
        if len(args) != 2:
            raise ValueError("Expected one literal Bash script")
        script = args.pop()
    return {
        "version": 1, "project_id": job["project_id"], "run_id": job["run_id"],
        "revision": job["revision"], "runner_id": job["runner_id"],
        "snapshot_id": job["snapshot_id"], "executable": str(program),
        "executable_sha256": sha256(program.read_bytes()).hexdigest(),
        "args": args, "script": script, "cwd": "/workspace", "access": "read-only",
        "network": "none", "timeout_seconds": job["timeout_seconds"],
        "policy_version": job["policy_version"],
    }


def _log(snapshot: Path) -> bytes:
    if snapshot.resolve(strict=True) != snapshot.absolute():
        raise ValueError("Expected a snapshot directory without links")
    directory = os.open(snapshot, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if os.listdir(directory) != ["app.log"]:
            raise ValueError("Expected only app.log in the snapshot")
        fd = os.open("app.log", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("Expected a regular app.log without hard links")
            data = stream.read(SNAPSHOT_LIMIT + 1)
            if len(data) > SNAPSHOT_LIMIT:
                raise ValueError("Snapshot exceeds 1 MiB")
            return data
    finally:
        os.close(directory)


@contextmanager
def _sandbox(snapshot: Path, snapshot_id: str):
    _program("/usr/bin/prlimit")
    data = _log(snapshot)
    if sha256(data).hexdigest() != snapshot_id:
        raise ValueError("Snapshot digest mismatch")
    with TemporaryDirectory(dir="/tmp") as private:
        workspace = Path(private)
        (workspace / "app.log").write_bytes(data)
        yield LinuxSandbox.prepare(workspace)


def prepare(job: dict, snapshot: Path) -> bytes:
    spec = _spec(job, job["argv"])
    raw = review.encode(spec)
    with _sandbox(snapshot, spec["snapshot_id"]):
        return raw


@contextmanager
def ready(spec: dict, snapshot: Path):
    """Recheck and stage the reviewed target before the caller requests its claim."""
    command = review.argv(spec)
    if _spec(spec, command) != spec:
        raise ValueError("Reviewed executable or scope changed")
    expected = EXPECTED.get(spec["snapshot_id"])
    with _sandbox(snapshot, spec["snapshot_id"]) as sandbox:
        with sandbox.launch(["/usr/bin/prlimit", *LIMITS, "--", *command]) as (argv, fds):
            available = True

            def execute(cancelled: Callable[[], bool]) -> dict:
                nonlocal available
                if not available:
                    raise RuntimeError("Launch opportunity consumed or expired")
                available = False
                return _execute(argv, fds, expected, cancelled)

            try:
                yield execute
            finally:
                available = False


def _report(outcome, code=None, stdout=b"", stderr=b"", expected=None):
    truncated = max(len(stdout), len(stderr)) > STREAM_LIMIT
    verification = "unmeasured"
    if outcome == "exited" and expected is not None:
        verification = "passed" if code == 0 and not truncated and stdout == expected else "failed"
    return {
        "outcome": outcome, "exit_code": code, "verification": verification,
        "stdout_base64": b64encode(stdout[:STREAM_LIMIT]).decode("ascii"),
        "stderr_base64": b64encode(stderr[:STREAM_LIMIT]).decode("ascii"),
        "truncated": truncated,
    }


def _execute(argv, fds, expected, cancelled):
    if cancelled():
        return _report("cancelled")
    deadline = monotonic() + TIMEOUT
    try:
        process = subprocess.Popen(
            argv, pass_fds=fds, cwd="/", env={}, start_new_session=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
    except OSError:
        return _report("launch_failed")

    stdout, stderr = bytearray(), bytearray()
    with process, DefaultSelector() as selector:
        try:
            selector.register(process.stdout, EVENT_READ, stdout)
            selector.register(process.stderr, EVENT_READ, stderr)
            while process.poll() is None or selector.get_map():
                remaining = deadline - monotonic()
                if remaining <= 0:
                    return _report("timed_out", None, stdout, stderr)
                if cancelled():
                    return _report("cancelled", None, stdout, stderr)
                for key, _ in selector.select(min(0.05, remaining)):
                    data = os.read(key.fd, 65536)
                    if not data:
                        selector.unregister(key.fd)
                    else:
                        key.data.extend(data[:STREAM_LIMIT + 1 - len(key.data)])
            return _report("exited", process.returncode, stdout, stderr, expected)
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
