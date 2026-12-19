"""Inspect local TCP listeners and publish a verified snapshot."""

from contextlib import contextmanager, ExitStack
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import sys
from tempfile import NamedTemporaryFile

import psutil


class ReportInterrupted(Exception):
    """The export was interrupted before the report became visible."""


def snapshot() -> dict:
    observed = datetime.now(timezone.utc).isoformat()
    partial = sys.platform.startswith("linux") and os.geteuid() != 0

    names = {}
    rows = []
    try:
        connections = psutil.net_connections(kind="tcp")
    except RuntimeError as error:
        raise OSError(f"Cannot read the local TCP table. {error}") from error
    for conn in connections:
        if conn.status != psutil.CONN_LISTEN:
            continue
        pid = conn.pid
        if pid is not None and pid not in names:
            try:
                names[pid] = psutil.Process(pid).name()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                names[pid] = None
        name = names.get(pid)
        partial |= name is None
        rows.append({"family": "IPv6" if conn.family == socket.AF_INET6 else "IPv4",
                     "address": conn.laddr.ip, "port": conn.laddr.port,
                     "pid": pid, "process": name})
    rows.sort(key=lambda row: (row["family"], row["address"], row["port"], row["pid"] or 0))
    return {"observed_at": observed, "partial": partial, "listeners": rows}


@contextmanager
def pinned_workspace(folder, reviewed_stat):
    """Keep publication in the directory whose identity was reviewed."""
    with ExitStack() as stack:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            create = kernel.CreateFileW
            create.restype = wintypes.HANDLE
            create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                               wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
            for parent in (*reversed(folder.parents), folder):
                handle = create(str(parent), 0x80, 3, None, 3, 0x02000000, None)
                if handle == ctypes.c_void_p(-1).value:
                    raise ctypes.WinError(ctypes.get_last_error())
                stack.callback(kernel.CloseHandle, wintypes.HANDLE(handle))
            pinned = folder
        else:
            fd = os.open(folder, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
            stack.callback(os.close, fd)
            pinned = Path("/proc/self/fd") / str(fd)
        if folder.resolve() != folder or not os.path.samestat(pinned.stat(), reviewed_stat):
            raise ValueError("Workspace changed after review. Request a new approval.")
        yield pinned


def export_report(report: dict, destination: Path):
    stream = NamedTemporaryFile(dir=destination.parent, mode="w", encoding="utf-8",
                               prefix=".shell-agent-", delete=False)
    staged = Path(stream.name)
    try:
        with stream:
            json.dump(report, stream, indent=2)
            stream.write("\n")
        data = staged.read_bytes()
        if json.loads(data.decode("utf-8")) != report:
            raise ValueError("Staged report failed verification.")
        info = staged.stat()
        proof = {"sha256": sha256(data).hexdigest(), "file_id": [info.st_dev, info.st_ino]}
        os.link(staged, destination)
    except KeyboardInterrupt as error:
        try:
            published = destination.samefile(staged)
        except FileNotFoundError:
            published = False
        if not published:
            raise ReportInterrupted from error
    finally:
        staged.unlink(missing_ok=True)
    return proof
