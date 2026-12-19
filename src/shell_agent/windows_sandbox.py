"""Run an approved command inside a dedicated Windows Sandbox VM."""
from contextlib import contextmanager
import ctypes
from dataclasses import dataclass, field
from typing import Callable
from importlib.resources import files
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
import stat
import subprocess
from tempfile import mkdtemp
from time import monotonic
from uuid import uuid4
from xml.etree import ElementTree as ET

from .listeners import pinned_workspace
from .sandbox import EXPORT_LIMIT, IsolationUnavailable


GUEST_ROOT = PureWindowsPath(r"C:\ShellAgent")
GUEST_EXPORT = GUEST_ROOT / "result" / "export"
POWERSHELL = PureWindowsPath(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
RUNNER_COMMAND = (
    f'{POWERSHELL} -NoProfile -NonInteractive -Command '
    "\"& ([ScriptBlock]::Create([IO.File]::ReadAllText('C:\\ShellAgent\\input\\runner.ps1')))\""
)


@contextmanager
def open_entry(path):
    """Hold Windows path identity while copying, without traversing a reparse point."""
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    handle = create(str(path), 0x80000000, 3, None, 3, 0x02200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        kernel.CloseHandle(wintypes.HANDLE(handle))
        raise
    try:
        yield fd, os.fstat(fd)
    finally:
        os.close(fd)


def copy_workspace(source, target, identity):
    with open_entry(source) as (_, info):
        if (info.st_dev, info.st_ino) != identity or source.resolve() != source:
            raise IsolationUnavailable("The sandbox workspace changed after review.")
        target.mkdir()

        def copy_children(folder, destination):
            for child in folder.iterdir():
                if child.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    continue
                with open_entry(child) as (fd, info):
                    if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                        continue
                    output = destination / child.name
                    if stat.S_ISDIR(info.st_mode):
                        output.mkdir()
                        copy_children(child, output)
                    elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                        with os.fdopen(fd, "rb", closefd=False) as src, output.open("xb") as dst:
                            shutil.copyfileobj(src, dst)

        copy_children(source, target)


def config_xml(root, *, private_copy=None):
    config = ET.Element("Configuration")
    for name in ("Networking", "ClipboardRedirection", "AudioInput", "VideoInput", "PrinterRedirection", "VGpu"):
        ET.SubElement(config, name).text = "Disable"
    mapped = ET.SubElement(config, "MappedFolders")
    for name in ("workspace", "input", "result"):
        folder = ET.SubElement(mapped, "MappedFolder")
        writable = name == "workspace" and private_copy is not None
        ET.SubElement(folder, "HostFolder").text = str(private_copy if writable else root / name)
        ET.SubElement(folder, "SandboxFolder").text = str(GUEST_ROOT / name)
        ET.SubElement(folder, "ReadOnly").text = "false" if writable or name == "result" else "true"
    return ET.tostring(config, encoding="unicode")


def read_result(directory, name, limit):
    with open_entry(directory) as (_, folder):
        if folder.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise IsolationUnavailable("The sandbox output directory is a reparse point.")
        with open_entry(directory / name) as (fd, info):
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise IsolationUnavailable("The sandbox returned an invalid output file.")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                return stream.read(limit + 1)


@dataclass(frozen=True)
class WindowsSandbox:
    workspace: Path
    workspace_identity: tuple[int, int]
    launcher: Path
    progress: Callable[[str], None] | None = field(default=None, repr=False, compare=False)
    guest_workspace = str(GUEST_ROOT / "workspace")
    guest_export = GUEST_EXPORT
    effects = "guest SYSTEM; read-only project copy; private temporary files; network disabled"

    @classmethod
    def prepare(cls, workspace):
        if workspace == Path(workspace.anchor):
            raise IsolationUnavailable("Choose a project directory as the sandbox workspace.")
        roots = [Path(os.environ["SystemRoot"]) / "System32",
                 Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WindowsApps"]
        launcher = next((p / "wsb.exe" for p in roots if os.path.lexists(p / "wsb.exe")), None)
        if launcher is None:
            raise IsolationUnavailable("Enable Windows Sandbox and install the client update that provides wsb.exe.")
        try:
            probe = subprocess.run([launcher, "list", "--raw"], capture_output=True, timeout=6,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
            if probe.returncode:
                raise IsolationUnavailable("Windows Sandbox could not list instances. Check the feature and client.")
            instances = json.loads(probe.stdout.decode("utf-8-sig"))["WindowsSandboxEnvironments"]
            if instances:
                raise IsolationUnavailable("Close the existing Windows Sandbox instance before submitting this command.")
            info = workspace.stat()
        except (OSError, subprocess.TimeoutExpired, ValueError, KeyError) as error:
            if isinstance(error, IsolationUnavailable):
                raise
            raise IsolationUnavailable("Windows Sandbox could not initialize.") from error
        return cls(workspace, (info.st_dev, info.st_ino), launcher)

    @staticmethod
    def resolve(name):
        if name.lower() in {"powershell", "powershell.exe", str(POWERSHELL).lower()}:
            return POWERSHELL
        raise FileNotFoundError("Windows Sandbox currently supports the guest's built-in Windows PowerShell.")

    def invoke(self, args, *, deadline, cancelled):
        with subprocess.Popen([self.launcher, *args, "--raw"], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                              creationflags=subprocess.CREATE_NO_WINDOW) as process:
            try:
                while True:
                    if cancelled is not None and cancelled():
                        raise KeyboardInterrupt
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(process.args, 0)
                    try:
                        stdout, stderr = process.communicate(timeout=min(remaining, 0.15))
                        break
                    except subprocess.TimeoutExpired:
                        pass
            except (KeyboardInterrupt, subprocess.TimeoutExpired):
                process.kill()
                process.communicate()
                raise
        if process.returncode:
            detail = (stderr or stdout)[:1200].decode("utf-8", errors="replace").strip()
            raise IsolationUnavailable(f"Windows Sandbox {args[0]} failed (exit {process.returncode}). {detail}")
        return stdout

    def run(self, argv, on_cancel, cancelled, output_limit, *, export_name=None, private_copy=None):
        started = monotonic()
        instance = str(uuid4())
        root = Path(mkdtemp(prefix="shell-agent-wsb-"))
        safe_to_remove = True
        event = "exited"
        try:
            if root.resolve().is_relative_to(self.workspace):
                raise IsolationUnavailable("Choose a project outside the Windows Sandbox exchange directory.")
            inputs, results = root / "input", root / "result"
            inputs.mkdir()
            results.mkdir()
            if export_name is not None:
                (results / "export").mkdir()
            reviewed = self.workspace.stat()
            if (reviewed.st_dev, reviewed.st_ino) != self.workspace_identity:
                raise IsolationUnavailable("The sandbox workspace changed after review.")
            if private_copy is None:
                with pinned_workspace(self.workspace, reviewed):
                    copy_workspace(self.workspace, root / "workspace", self.workspace_identity)
            (inputs / "runner.ps1").write_bytes(files("shell_agent").joinpath("windows_runner.ps1").read_bytes())
            (inputs / "command.json").write_text(json.dumps({
                "executable": str(argv[0]), "arguments": subprocess.list2cmdline(argv[1:]),
                "outputLimit": output_limit,
            }), encoding="utf-8")
            if cancelled is not None and cancelled():
                on_cancel()
                return (None, b"", b"", monotonic() - started, False), "cancelled"

            setup_complete = False
            try:
                safe_to_remove = False
                if self.progress:
                    self.progress("Starting a fresh Windows Sandbox and waiting for PowerShell…")
                startup = monotonic()
                startup_deadline = startup + 75
                config = config_xml(root, private_copy=private_copy)
                response = self.invoke(["start", "--id", instance, "--config", config],
                                       deadline=startup_deadline, cancelled=cancelled)
                if str(json.loads(response.decode("utf-8-sig"))["Id"]).casefold() != instance:
                    raise IsolationUnavailable("Windows Sandbox did not confirm the requested instance.")
                setup_complete = True
                # Wait for the guest's actual interpreter before starting the command budget.
                self.invoke(["exec", "--id", instance, "--run-as", "System",
                             "--command", f'{POWERSHELL} -NoProfile -NonInteractive -Command "exit 0"'],
                            deadline=startup_deadline, cancelled=cancelled)
                if self.progress:
                    self.progress(f"Sandbox ready after {monotonic() - startup:.1f}s. Running the approved command…")
                executing = monotonic()
                self.invoke(["exec", "--id", instance, "--run-as", "System", "--command", RUNNER_COMMAND],
                            deadline=monotonic() + 15, cancelled=cancelled)
                if self.progress:
                    self.progress(f"Command runner returned after {monotonic() - executing:.1f}s. Closing the sandbox…")
            except (KeyboardInterrupt, subprocess.TimeoutExpired) as error:
                on_cancel()
                event = "cancelled" if isinstance(error, KeyboardInterrupt) else "timed_out"
            finally:
                try:
                    self.invoke(["stop", "--id", instance], deadline=monotonic() + 15, cancelled=None)
                    safe_to_remove = True
                except (IsolationUnavailable, OSError, subprocess.TimeoutExpired) as error:
                    if setup_complete or event != "exited":
                        raise IsolationUnavailable(
                            f"Could not confirm Windows Sandbox shutdown. Instance: {instance}. Exchange: {root}"
                        ) from error
            if event != "exited":
                return (None, b"", b"", monotonic() - started, False), event
            metadata = json.loads(read_result(results, "result.json", 512))
            exit_code = metadata["exitCode"]
            if type(exit_code) is not int or not -(2**31) <= exit_code < 2**31:
                raise IsolationUnavailable("Windows Sandbox returned an invalid exit status.")
            stdout = read_result(results, "stdout", output_limit)
            stderr = read_result(results, "stderr", output_limit)
            truncated = metadata["truncated"] is True or max(len(stdout), len(stderr)) > output_limit
            artifact = None
            if exit_code == 0 and export_name is not None:
                try:
                    with open_entry(results) as (_, folder):
                        if folder.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                            raise IsolationUnavailable("The sandbox result directory changed.")
                        artifact = read_result(results / "export", export_name, EXPORT_LIMIT)
                except FileNotFoundError:
                    pass
            return (exit_code, stdout[:output_limit], stderr[:output_limit],
                    monotonic() - started, truncated, artifact), event
        except (KeyError, UnicodeError, json.JSONDecodeError) as error:
            raise IsolationUnavailable("Windows Sandbox returned an invalid execution result.") from error
        finally:
            if safe_to_remove:
                shutil.rmtree(root)
