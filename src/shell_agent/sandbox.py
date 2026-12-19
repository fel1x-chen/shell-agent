"""Linux command isolation using Bubblewrap and libseccomp."""
from contextlib import contextmanager
import ctypes
from dataclasses import dataclass
import errno
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
from tempfile import TemporaryFile


EXPORT_LIMIT = 256 * 1024


class IsolationUnavailable(ValueError):
    pass


def write_filter(fd):
    library = ctypes.CDLL("libseccomp.so.2")
    library.seccomp_init.argtypes = [ctypes.c_uint32]
    library.seccomp_init.restype = ctypes.c_void_p
    library.seccomp_release.argtypes = [ctypes.c_void_p]
    library.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    library.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    library.seccomp_export_bpf.argtypes = [ctypes.c_void_p, ctypes.c_int]
    allow = 0x7fff0000
    deny = 0x00050000 | errno.EACCES
    rules = library.seccomp_init(allow)
    if not rules:
        raise IsolationUnavailable("Could not create the sandbox system-call filter.")
    try:
        for name in (b"socket", b"socketpair", b"io_uring_setup"):
            number = library.seccomp_syscall_resolve_name(name)
            if number < 0 or library.seccomp_rule_add(rules, deny, number, 0):
                raise IsolationUnavailable("Could not enforce the sandbox socket policy.")
        number = library.seccomp_syscall_resolve_name(b"socketcall")
        if number >= 0 and library.seccomp_rule_add(rules, deny, number, 0):
            raise IsolationUnavailable("Could not enforce the sandbox socket policy.")
        if library.seccomp_export_bpf(rules, fd):
            raise IsolationUnavailable("Could not export the sandbox system-call filter.")
    finally:
        library.seccomp_release(rules)


@dataclass(frozen=True)
class LinuxSandbox:
    workspace: Path
    workspace_identity: tuple[int, int]
    launcher: Path = Path("/usr/bin/bwrap")
    guest_workspace = "/workspace"
    guest_export = PurePosixPath("/result")
    effects = "workspace and system runtime read-only; private temporary files; network disabled"

    @classmethod
    def prepare(cls, workspace):
        if not sys.platform.startswith("linux"):
            raise IsolationUnavailable("Native command isolation is unavailable on this platform.")
        try:
            stat = workspace.stat()
            sandbox = cls(workspace, (stat.st_dev, stat.st_ino))
            if not sandbox.launcher.is_file() or not os.access(sandbox.launcher, os.X_OK):
                raise IsolationUnavailable("Install Bubblewrap at /usr/bin/bwrap to use command isolation.")
            if workspace == Path("/") or not workspace.is_dir():
                raise IsolationUnavailable("Choose a project directory as the sandbox workspace.")
            with sandbox.launch(("/usr/bin/true",)) as (argv, fds):
                probe = subprocess.run(argv, pass_fds=fds, env={}, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                       timeout=4, check=False)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise IsolationUnavailable("Bubblewrap or libseccomp could not initialize.") from error
        if probe.returncode:
            reason = probe.stderr[:1024].decode(errors="replace").strip()
            raise IsolationUnavailable(f"Bubblewrap capability check failed. {reason}")
        return sandbox

    @staticmethod
    def resolve(name):
        requested = Path(name)
        candidates = (requested,) if requested.is_absolute() else (
            Path("/usr/bin") / requested, Path("/usr/local/bin") / requested,
        ) if requested.name == name else ()
        for path in candidates:
            resolved = path.resolve()
            if resolved.is_relative_to("/usr") and resolved.is_file() and os.access(resolved, os.X_OK):
                return resolved
        raise FileNotFoundError(f"Sandbox executable {name!r} must be available under /usr.")

    @contextmanager
    def workspace_fd(self):
        fd = os.open(self.workspace, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            stat = os.fstat(fd)
            if (stat.st_dev, stat.st_ino) != self.workspace_identity:
                raise IsolationUnavailable("The sandbox workspace changed after review. Submit the command again.")
            yield fd
        finally:
            os.close(fd)

    @contextmanager
    def launch(self, command, *, output_fd=None, output_name=None, private_copy=None):
        if (private_copy is not None or output_fd is not None) and not os.access("/usr/bin/prlimit", os.X_OK):
            raise IsolationUnavailable("Install util-linux to enforce sandbox file size limits.")
        with TemporaryFile() as filter_file, self.workspace_fd() as workspace_fd:
            fd = filter_file.fileno()
            write_filter(fd)
            filter_file.seek(0)
            args = [
                str(self.launcher), "--unshare-user", "--disable-userns", "--unshare-pid",
                "--unshare-net", "--unshare-ipc", "--unshare-uts", "--die-with-parent",
                "--cap-drop", "ALL", "--clearenv", "--ro-bind", "/usr", "/usr",
            ]
            for name in ("bin", "sbin", "lib", "lib64", "lib32", "libx32"):
                path = Path("/") / name
                if path.is_symlink() and path.resolve().is_relative_to("/usr"):
                    args.extend(("--symlink", os.readlink(path), str(path)))
                elif path.is_dir():
                    args.extend(("--ro-bind", str(path), str(path)))
            fds = (fd,)
            if private_copy is None:
                args.extend(("--ro-bind-fd", str(workspace_fd), "/workspace"))
                fds += (workspace_fd,)
            else:
                from .workspace_changes import MAX_BYTES
                args.extend(("--bind", str(private_copy), "/workspace"))
                command = ["/usr/bin/prlimit", f"--fsize={MAX_BYTES}:{MAX_BYTES}", "--", *command]
            if output_fd is not None:
                args.extend(("--dir", str(self.guest_export), "--bind-fd", str(output_fd),
                             str(self.guest_export / output_name)))
                fds += (output_fd,)
                limit = EXPORT_LIMIT + 1
                command = ["/usr/bin/prlimit", f"--fsize={limit}:{limit}", "--", *command]
            args.extend((
                "--tmpfs", "/tmp",
                "--dev", "/dev", "--proc", "/proc", "--remount-ro", "/",
                "--chdir", "/workspace", "--setenv", "PATH", "/usr/bin:/usr/local/bin",
                "--setenv", "HOME", "/tmp", "--setenv", "TMPDIR", "/tmp",
                "--seccomp", str(fd), "--", *(str(part) for part in command),
            ))
            yield args, fds
