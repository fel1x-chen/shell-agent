"""Bounded private workspace copies and reviewed publication."""
from codecs import BOM_UTF8, BOM_UTF16_LE, BOM_UTF16_BE
from collections import defaultdict
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from difflib import unified_diff
from hashlib import sha256
import os
from pathlib import Path
import stat
from tempfile import mkdtemp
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


def describe(entry):
    if entry.data is None:
        return {"type": "directory"}
    return {"type": "file", "bytes": len(entry.data), "sha256": sha256(entry.data).hexdigest()}


def text_diff(old, new, budget):
    if not budget or max(len(old), len(new)) > 32 * 1024:
        return None

    def decode(data, label):
        if data.startswith(BOM_UTF8):
            return data.decode("utf-8-sig"), label + " (UTF-8 BOM)"
        if data.startswith((BOM_UTF16_LE, BOM_UTF16_BE)):
            return data.decode("utf-16"), label + " (UTF-16 BOM)"
        return data.decode("utf-8"), label

    try:
        left, source = decode(old, "before")
        right, destination = decode(new, "after")
    except UnicodeDecodeError:
        return None
    if any(not ch.isprintable() and ch not in "\r\n\t" for ch in left + right):
        return None
    if max(left.count("\n"), right.count("\n")) > 1000:
        return None
    lines = unified_diff(left.splitlines(True), right.splitlines(True), fromfile=source, tofile=destination)
    diff = "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in lines)
    return diff if len(diff) <= budget else None


def changes_for(before, after):
    added = after.keys() - before.keys()
    removed = before.keys() - after.keys()
    edited = []
    for name in before.keys() & after.keys():
        if (before[name].data is None) != (after[name].data is None):
            raise ValueError(f"Cannot replace a directory with a file or vice versa: {name!r}")
        if before[name].data != after[name].data:
            edited.append(name)
    if os.name == "nt" and {p.casefold() for p in added} & {p.casefold() for p in removed}:
        raise ValueError("A case-only rename is unsupported. Use a distinct destination name.")
    # A move is a content match. Apply its destination before removing the source.
    sources = defaultdict(list)
    for name in sorted(removed):
        if before[name].data is not None:
            sources[before[name].data].append(name)
    moves = {}
    changes = []
    budget = 64 * 1024
    for action, paths in (("add", sorted(added)), ("edit", sorted(edited)),
                          ("delete", sorted(removed, reverse=True))):
        for name in paths:
            old, new = before.get(name), after.get(name)
            item = {"action": action, "path": name}
            if old:
                item["before"] = describe(old)
            if new:
                item["after"] = describe(new)
            if action == "add" and sources.get(new.data):
                item["move_from"] = sources[new.data].pop()
                moves[item["move_from"]] = name
            elif name in moves:
                item["move_to"] = moves[name]
            elif (old or new).data is not None:
                diff = text_diff(old.data if old else b"", new.data if new else b"", budget)
                if diff:
                    item["diff"] = diff
                    budget -= len(diff)
            changes.append(item)
    return changes


@contextmanager
def pinned_target(root, identity, name, directories):
    with ExitStack() as stack:
        parent = stack.enter_context(directory(root, identity))
        path = Path(name)
        for part in reversed(path.parents):
            if part.parts:
                parent = stack.enter_context(directory(parent / part.name, directories[part.as_posix()]))
        yield parent / path.name


def publish_file(target, old, new):
    """Claim the old name, check the claimed bytes, and never replace a competing destination."""
    scratch = Path(mkdtemp(prefix=".shell-agent-", dir=target.parent))
    staged = scratch / "new"
    backup = scratch / "original"
    try:
        if new:
            with staged.open("xb") as stream:
                stream.write(new.data)
            if old and os.name != "nt":
                staged.chmod(old.mode & 0o777)
            elif os.name != "nt":
                staged.chmod(0o600)
            if read_file(staged, staged.lstat(), MAX_BYTES).data != new.data:
                raise ValueError("Staged bytes did not match the reviewed file.")
        if old:
            if read_file(target, target.lstat(), MAX_BYTES) != old:
                raise ValueError(f"Source changed after review: {target.name!r}")
            target.rename(backup)
            claimed = read_file(backup, backup.lstat(), MAX_BYTES)
            if claimed.identity[:5] != old.identity[:5] or claimed.data != old.data:
                raise ValueError(f"Source changed during publication: {target.name!r}")
        if new:
            os.link(staged, target)
            staged.unlink()
            if read_file(target, target.lstat(), MAX_BYTES).data != new.data:
                raise ValueError(f"Published bytes changed: {target.name!r}")
        if old:
            if read_file(backup, backup.lstat(), MAX_BYTES) != claimed:
                raise ValueError(f"Original changed during publication: {target.name!r}")
            backup.unlink()
    finally:
        staged.unlink(missing_ok=True)
        if os.path.lexists(backup):
            try:
                os.link(backup, target, follow_symlinks=False)
                backup.unlink()
            except OSError as error:
                raise ValueError(f"Conflict at {target.name!r}. Original retained in sibling "
                                 f"{scratch.name}/original. Check both files.") from error
        scratch.rmdir()


def apply_changes(run, identity, before, after, changes, cancelled):
    run.record_updates(changes)
    root = run.workspace
    if snapshot(root, identity, cancelled) != before:
        raise ValueError("The workspace changed during review. Generate a fresh preview.")
    if changes_for(before, after) != changes:
        raise ValueError("The staged contents changed after review.")
    directories = {name: entry.identity for name, entry in before.items() if entry.data is None}
    deadline = monotonic() + STAGE_SECONDS
    for item in changes:
        check_time(deadline, cancelled)
        name = item["path"]
        old, new = before.get(name), after.get(name)
        with pinned_target(root, identity, name, directories) as target:
            run.mark_update(name, "unknown")
            if new and new.data is None:
                target.mkdir(mode=0o700)
                info = target.lstat()
                if not local_directory(info):
                    raise ValueError(f"Unexpected directory replacement: {name!r}")
                directories[name] = info.st_dev, info.st_ino
            elif old and old.data is None:
                info = target.lstat()
                if not local_directory(info) or (info.st_dev, info.st_ino) != old.identity:
                    raise ValueError(f"Directory changed after review: {name!r}")
                target.rmdir()
            else:
                publish_file(target, old, new)
            if new is None and os.path.lexists(target):
                raise ValueError(f"Removed path was recreated: {name!r}")
            run.mark_update(name, "applied")
    observed = snapshot(root, identity, cancelled)
    if observed.keys() != after.keys() or any(observed[p].data != after[p].data for p in after):
        raise ValueError("The workspace does not match the reviewed result. Check concurrent edits.")


def format_changes(items):
    lines = []
    for item in items:
        lines.append(f"{item['action'].upper()}  {item['path']!r}")
        if "move_from" in item:
            lines.append(f"Move from {item['move_from']!r}")
        if "move_to" in item:
            lines.append(f"Move to {item['move_to']!r}")
        for label in ("before", "after"):
            if label in item:
                info = item[label]
                summary = "directory" if info["type"] == "directory" else f"{info['bytes']} bytes, SHA-256 {info['sha256']}"
                lines.append(f"{label.title()}  {summary}")
        if "diff" in item:
            lines.append(item["diff"].rstrip("\n"))
        lines.append("")
    return "\n".join(lines)
