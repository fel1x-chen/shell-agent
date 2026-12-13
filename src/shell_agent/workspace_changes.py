"""Bounded private workspace copies and reviewed publication."""
from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import stat
from time import monotonic

from .listeners import pinned_workspace
from .log_archive import local_file, source_identity
from .workspace_files import local_directory, open_readonly


MAX_ENTRIES = 2048
MAX_BYTES = 32 * 1024 * 1024
STAGE_SECONDS = 15


@dataclass(frozen=True)
class Entry:
    data: bytes | None
    identity: tuple
    mode: int
    mtime_ns: int


def check_time(deadline, cancelled):
    if cancelled and cancelled():
        raise InterruptedError("Workspace operation cancelled.")
    if monotonic() >= deadline:
        raise ValueError("Workspace staging time limit exceeded. Choose a smaller folder.")


@contextmanager
def directory(path, identity):
    if os.name == "nt":
        info = path.lstat()
        if not local_directory(info) or (info.st_dev, info.st_ino) != identity:
            raise ValueError("Workspace directory changed or became a link.")
        with pinned_workspace(path, info) as folder:
            yield folder
    else:
        fd = os.open(path, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            if (info.st_dev, info.st_ino) != identity:
                raise ValueError("Workspace directory changed.")
            yield Path("/proc/self/fd") / str(fd)
        finally:
            os.close(fd)


def read_file(path, info, remaining):
    if not local_file(info):
        raise ValueError(f"Workspace requires regular files without links: {path.name!r}")
    with os.fdopen(open_readonly(path), "rb") as stream:
        fd = stream.fileno()
        opened = os.fstat(fd)
        if not local_file(opened) or not os.path.samestat(info, opened):
            raise ValueError(f"File changed during inspection: {path.name!r}")
        if opened.st_size > remaining:
            raise ValueError("Workspace exceeds the 32 MiB staging limit.")
        identity = source_identity(opened, fd=fd)
        data = stream.read(opened.st_size + 1)
        if len(data) != opened.st_size or source_identity(os.fstat(fd), fd=fd) != identity:
            raise ValueError(f"File changed during inspection: {path.name!r}")
        return Entry(data, identity, opened.st_mode, opened.st_mtime_ns)


def snapshot(root, identity, cancelled=None, *, measure=False):
    """Read regular files by handle. Do not silently omit unsupported entries."""
    tree = {}
    remaining = MAX_BYTES
    deadline = monotonic() + STAGE_SECONDS

    def visit(folder, prefix, depth):
        nonlocal remaining
        with os.scandir(folder) as children:
            for item in children:
                check_time(deadline, cancelled)
                if len(tree) >= MAX_ENTRIES or depth > 32:
                    raise ValueError("Choose a workspace with at most 2,048 entries and 32 levels.")
                if not item.name.isprintable() or (os.name == "nt" and (
                    os.path.isreserved(item.name) if hasattr(os.path, "isreserved")
                    else ":" in item.name or item.name.endswith((" ", ".")) or Path(item.name).is_reserved()
                )):
                    raise ValueError(f"Unsupported workspace name: {item.name!r}")
                name = prefix + item.name
                path = folder / item.name
                info = path.lstat()
                if info.st_dev != identity[0]:
                    raise ValueError(f"Nested filesystems are unsupported: {name!r}")
                if local_directory(info):
                    key = info.st_dev, info.st_ino
                    tree[name] = Entry(None, key, info.st_mode, info.st_mtime_ns)
                    with directory(path, key) as child:
                        visit(child, name + "/", depth + 1)
                elif measure:
                    remaining -= info.st_size
                    if remaining < 0:
                        raise ValueError("Workspace exceeds the 32 MiB staging limit.")
                    tree[name] = None
                else:
                    entry = read_file(path, info, remaining)
                    remaining -= len(entry.data)
                    tree[name] = entry

    if root.resolve(strict=True) != root:
        raise ValueError("The workspace path changed after approval.")
    with directory(root, identity) as folder:
        visit(folder, "", 1)
    check_time(deadline, cancelled)
    return tree


class StageMonitor:
    """Check growth between process polls, then collect only a bounded final snapshot."""
    def __init__(self, root, cancelled):
        self.root = root
        self.cancelled = cancelled
        info = root.stat()
        self.identity = info.st_dev, info.st_ino
        self.error = None
        self.next_check = 0

    def __call__(self):
        if self.cancelled and self.cancelled():
            return True
        if monotonic() >= self.next_check:
            self.next_check = monotonic() + 0.25
            try:
                snapshot(self.root, self.identity, measure=True)
            except FileNotFoundError:
                # A file may have moved while the guest is still running.
                pass
            except (ValueError, OSError) as error:
                self.error = error
                return True
        return False


def populate(root, tree, cancelled):
    deadline = monotonic() + STAGE_SECONDS
    for name, entry in tree.items():
        check_time(deadline, cancelled)
        target = root / name
        if entry.data is None:
            target.mkdir()
        else:
            with target.open("xb") as stream:
                stream.write(entry.data)
            if os.name != "nt" and entry.mode & stat.S_IXUSR:
                target.chmod(0o700)
            os.utime(target, ns=(entry.mtime_ns, entry.mtime_ns))
    for name, entry in reversed(tree.items()):
        if entry.data is None:
            os.utime(root / name, ns=(entry.mtime_ns, entry.mtime_ns))
    check_time(deadline, cancelled)
