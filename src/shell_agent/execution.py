"""Review commands under restricted, isolated, or explicit host execution."""
from dataclasses import dataclass
from contextlib import ExitStack
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
import signal
import subprocess
from time import monotonic, sleep

import psutil

from .readonly_git import local_repository, restricted_arguments
from .sandbox import EXPORT_LIMIT, LinuxSandbox
from .tool_help import binary_fingerprint
from .windows_sandbox import WindowsSandbox
from .workspace_changes import Entry, StageMonitor, populate, snapshot


class PolicyError(ValueError):
    def __init__(self, reason, message, decision="unsupported"):
        super().__init__(message)
        self.reason = reason
        self.decision = decision


class Denied(PolicyError):
    def __init__(self, message, reason="restricted_operation"):
        super().__init__(reason, message, "denied")


@dataclass(frozen=True)
class Proposal:
    executable: Path | str
    arguments: tuple[str, ...]
    cwd: Path
    policy: str = "restricted"
    mode: str = "direct"
    targets: tuple[str, ...] | None = ()
    sandbox: LinuxSandbox | WindowsSandbox | None = None
    export_name: str | None = None

    def details(self):
        info = self.cwd.stat()
        identity = {"directory_id": (info.st_dev, info.st_ino)}
        if isinstance(self.executable, Path) and not isinstance(self.sandbox, WindowsSandbox):
            identity["executable_id"] = binary_fingerprint(self.executable)
        if self.sandbox is not None:
            if isinstance(self.sandbox, (LinuxSandbox, WindowsSandbox)):
                identity["launcher"] = str(self.sandbox.launcher)
                identity["launcher_id"] = binary_fingerprint(self.sandbox.launcher)
            export = ({"guest_output": str(self.sandbox.guest_export / self.export_name),
                       "destination": str(self.cwd / self.export_name)} if self.export_name else {})
            writable = self.policy == "workspace"
            effects = ("private writable workspace copy (32 MiB, 2,048 entries), no network; "
                       "host changes require a separate review" if writable else self.sandbox.effects)
            return {**identity, "decision": "approval_required", "reason": self.policy + "_command",
                    "executable": str(self.executable), "arguments": self.arguments,
                    "cwd": self.sandbox.guest_workspace, "workspace_source": str(self.cwd),
                    "workspace_identity": self.sandbox.workspace_identity,
                    "mode": self.mode, "policy": self.policy, "targets": None,
                    "output": "captured stdout and stderr",
                    "effects": effects, **export}
        if self.policy == "host":
            effects = "current-account file and network access; targets unknown"
        elif self.arguments == ("--version",):
            effects = "read installed Git version"
        elif not os.path.lexists(self.cwd / ".git"):
            effects = "No local .git directory. Select the repository root for restricted Git reads."
        else:
            effects = "read Git repository and working tree"
        return {**identity, "decision": "approval_required", "reason": self.policy + "_command",
                "output": "captured stdout and stderr; host code may redirect output" if self.policy == "host" else "captured stdout and stderr",
                "effects": effects,
                "executable": str(self.executable), "arguments": self.arguments,
                "cwd": str(self.cwd), "mode": self.mode, "policy": self.policy,
                "targets": self.targets}


def resolve_program(name, cwd):
    path = Path(name)
    if os.name == "nt" and path.suffix.lower() in {".cmd", ".bat"}:
        raise PolicyError("batch_unsupported", "Windows batch files are unsupported. Choose a native executable or PowerShell script.")
    if os.name == "nt" and not path.suffix:
        path = path.with_suffix(".exe")
    if path.is_absolute() or os.path.dirname(name):
        candidates = [cwd / path]
    else:
        candidates = (Path(d) / path for d in os.get_exec_path()
                      if Path(d).is_absolute() and Path(d).resolve() != cwd)
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            resolved = candidate.resolve()
            if os.name == "nt" and resolved.suffix.lower() != ".exe":
                raise PolicyError("executable_format", "Expected a native Windows .exe file.")
            return candidate.absolute()
    raise FileNotFoundError(f"Executable {name!r} was not found. Check its path or installation.")


def propose(command, cwd, *, host=False, sandbox=None):
    if not command or not command[0]:
        raise PolicyError("empty_command", "Enter an executable and its arguments.", "invalid")
    name, args = command[0], tuple(command[1:])
    if host or sandbox is not None:
        program = resolve_program(name, cwd) if sandbox is None else sandbox.resolve(name)
        shell = program.stem.lower()
        if shell == "cmd":
            raise PolicyError("batch_unsupported", "CMD and Windows batch execution are unsupported.")
        mode = "shell" if shell in {"bash", "zsh", "powershell", "pwsh", "sh", "dash"} else "direct"
        policy = "host" if sandbox is None else "isolated"
        return Proposal(program, args, cwd, policy, mode, None, sandbox)
    requested = Proposal(name, args, cwd)
    if name == "git" and args[:1] == ("clean",):
        raise Denied("Denied: deleting untracked files is outside the approved operations.")
    args = restricted_arguments(args) if name == "git" else None
    if args is None:
        preview = {**requested.details(), "decision": "unsupported", "reason": "outside_restricted_scope",
                   "effects": "none; command will not start"}
        raise PolicyError("outside_restricted_scope", "Requested command: " + json.dumps(preview) +
                         "\nUnsupported by local execution policy. No process started.")
    return Proposal(resolve_program("git", cwd), args, cwd)


OUTPUT_LIMIT = 65536
TIMEOUT = 10


@dataclass
class ProcessResult:
    returncode: int | None
    stdout: bytes
    stderr: bytes
    elapsed: float
    truncated: bool
    artifact: bytes | None = None
    trees: tuple[dict[str, Entry], dict[str, Entry]] | None = None
    collection_error: str | None = None


def available(stream):
    if os.name == "nt":
        import ctypes
        import msvcrt
        from ctypes import wintypes
        size = wintypes.DWORD()
        ok = ctypes.windll.kernel32.PeekNamedPipe(
            wintypes.HANDLE(msvcrt.get_osfhandle(stream.fileno())), None, 0, None, ctypes.byref(size), None)
        if not ok:
            error = ctypes.windll.kernel32.GetLastError()
            if error in (109, 232):
                return 0
            raise ctypes.WinError(error)
        return size.value
    import array
    import fcntl
    import termios
    size = array.array("i", [0])
    fcntl.ioctl(stream.fileno(), termios.FIONREAD, size, True)
    return size[0]


def drain(stream, buffer):
    size = min(available(stream), 65536)
    if not size:
        return False
    data = os.read(stream.fileno(), size)
    remaining = OUTPUT_LIMIT - len(buffer)
    buffer.extend(data[:remaining])
    return len(data) > remaining


def terminate(process):
    if os.name != "nt":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    else:
        children = []
        try:
            parent = psutil.Process(process.pid)
            children = parent.children(recursive=True)
            parent.kill()
        except psutil.NoSuchProcess:
            pass
        for child in children:
            try:
                child.kill()
            except psutil.NoSuchProcess:
                pass
        psutil.wait_procs(children, timeout=2)
    process.wait()


def execute(proposal, run, *, cancelled=None):
    if proposal.sandbox is not None and proposal.sandbox.workspace != proposal.cwd:
        raise Denied("The sandbox belongs to another workspace.")
    try:
        run.claim_command(proposal.details())
    except ValueError as error:
        raise Denied(str(error)) from error
    if cancelled is not None and cancelled():
        run.transition("running", "cancelling", "termination_requested")
        return ProcessResult(None, b"", b"", 0, False), "cancelled"
    if proposal.policy != "workspace":
        return run_process(proposal, run, cancelled)
    before = snapshot(proposal.cwd, proposal.sandbox.workspace_identity, cancelled)
    with TemporaryDirectory(prefix="shell-agent-work-") as tmp:
        private = Path(tmp).resolve()
        if private.is_relative_to(proposal.cwd):
            raise Denied("Choose a workspace outside the temporary staging area.")
        populate(private, before, cancelled)
        monitor = StageMonitor(private, cancelled)
        result, event = run_process(proposal, run, monitor, private)
        if monitor.error:
            raise monitor.error
        if event == "exited" and result.returncode == 0:
            try:
                result.trees = before, snapshot(private, monitor.identity, cancelled)
            except InterruptedError:
                raise
            except (OSError, ValueError) as error:
                result.collection_error = str(error)
        return result, event


def run_process(proposal, run, cancelled, private_copy=None):
    if isinstance(proposal.sandbox, WindowsSandbox):
        def mark_cancelling():
            run.transition("running", "cancelling", "termination_requested")

        options = {"export_name": proposal.export_name} if proposal.export_name is not None else {}
        if private_copy is not None:
            options["private_copy"] = private_copy
        result, event = proposal.sandbox.run(
            [proposal.executable, *proposal.arguments], mark_cancelling, cancelled, OUTPUT_LIMIT, **options,
        )
        return ProcessResult(*result), event
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ}
    if proposal.policy == "host":
        paths = ("HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "LOCALAPPDATA", "APPDATA", "TMPDIR", "TEMP", "TMP")
        if os.name == "nt":
            paths += ("ProgramFiles", "PSModuleAnalysisCachePath")
        env.update({key: os.environ[key] for key in paths if key in os.environ})
        env["PATH"] = os.environ.get("PATH", os.defpath)
    elif proposal.policy == "restricted":
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="",
                   GIT_TERMINAL_PROMPT="0", GIT_PAGER="cat", GIT_NO_LAZY_FETCH="1",
                   GIT_ATTR_NOSYSTEM="1")
        if Path(proposal.executable).stem == "git" and proposal.arguments != ("--version",):
            env.update(GIT_DIR=".git", GIT_WORK_TREE=".")
            if not local_repository(proposal, env):
                raise Denied("Select the repository root with a local .git directory. Restricted Git blocks "
                             "external metadata, filters, includes and unreadable configuration.")
    started = monotonic()
    stdout, stderr = bytearray(), bytearray()
    truncated = False
    event = "exited"
    artifact = None
    with ExitStack() as stack:
        argv = [proposal.executable, *proposal.arguments]
        launch_options = {}
        staged = None
        if proposal.sandbox is not None:
            options = {}
            if private_copy is not None:
                options["private_copy"] = private_copy
            if proposal.export_name is not None:
                staged = stack.enter_context(NamedTemporaryFile(buffering=0))
                # An untouched slot is different from an explicitly generated empty text file.
                staged.write(b"\xff")
                options = {"output_fd": staged.fileno(), "output_name": proposal.export_name}
            argv, fds = stack.enter_context(proposal.sandbox.launch(argv, **options))
            launch_options["pass_fds"] = fds
        process = stack.enter_context(subprocess.Popen(
            argv, cwd="/" if proposal.sandbox is not None else proposal.cwd, env=env,
            start_new_session=os.name != "nt", bufsize=0,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **launch_options,
        ))
        try:
            while process.poll() is None:
                if cancelled is not None and cancelled():
                    raise KeyboardInterrupt
                truncated |= drain(process.stdout, stdout)
                truncated |= drain(process.stderr, stderr)
                if monotonic() - started >= TIMEOUT:
                    raise subprocess.TimeoutExpired(process.args, TIMEOUT)
                sleep(0.005)
        except (KeyboardInterrupt, subprocess.TimeoutExpired) as error:
            run.transition("running", "cancelling", "termination_requested")
            terminate(process)
            event = "timed_out" if isinstance(error, subprocess.TimeoutExpired) else "cancelled"
        # Read only bytes queued at exit. A descendant may still own the pipe.
        for stream, buffer in ((process.stdout, stdout), (process.stderr, stderr)):
            queued = available(stream)
            while queued:
                data = os.read(stream.fileno(), min(queued, 65536))
                remaining = OUTPUT_LIMIT - len(buffer)
                buffer.extend(data[:remaining])
                truncated |= len(data) > remaining
                queued -= len(data)
        if staged is not None and event == "exited" and process.returncode == 0:
            data = os.pread(staged.fileno(), EXPORT_LIMIT + 1, 0)
            artifact = None if data == b"\xff" else data
    return ProcessResult(process.returncode, bytes(stdout), bytes(stderr), monotonic() - started, truncated, artifact), event
