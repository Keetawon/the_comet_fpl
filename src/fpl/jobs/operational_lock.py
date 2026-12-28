"""Crash-recoverable local job locks; uncertain owners and database WALs fail closed."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, BinaryIO
from uuid import uuid4

_WINDOWS_EPOCH_OFFSET_100NS = 116_444_736_000_000_000
_PID_RECYCLE_CLOCK_SKEW_NS = 60_000_000_000  # 60 seconds conservative clock-skew margin


def _pid_creation_time_ns(pid: int) -> int | None:
    """Return the OS kernel creation timestamp (Unix epoch ns) for ``pid``, or None if unknown."""
    if pid <= 0:
        return None
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class _FileTime(ctypes.Structure):
            _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

        if pid > 0xFFFFFFFF:
            return None
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.GetProcessTimes.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_FileTime),
            ctypes.POINTER(_FileTime),
            ctypes.POINTER(_FileTime),
            ctypes.POINTER(_FileTime),
        ]
        kernel.GetProcessTimes.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        # PROCESS_QUERY_LIMITED_INFORMATION (0x1000) reads creation time without write access.
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        try:
            creation, exited, kernel_t, user_t = _FileTime(), _FileTime(), _FileTime(), _FileTime()
            if not kernel.GetProcessTimes(
                handle,
                ctypes.byref(creation),
                ctypes.byref(exited),
                ctypes.byref(kernel_t),
                ctypes.byref(user_t),
            ):
                return None
            ticks = (int(creation.dwHighDateTime) << 32) | int(creation.dwLowDateTime)
            if ticks < _WINDOWS_EPOCH_OFFSET_100NS:
                return None
            return (ticks - _WINDOWS_EPOCH_OFFSET_100NS) * 100
        finally:
            kernel.CloseHandle(handle)
    if sys.platform.startswith("linux"):
        try:
            clk_tck = os.sysconf("SC_CLK_TCK")
            stat_text = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
            rparen = stat_text.rfind(")")
            if rparen < 0 or clk_tck <= 0:
                return None
            fields = stat_text[rparen + 2 :].split()
            start_ticks = int(fields[19])
            btime = None
            for line in Path("/proc/stat").read_text(encoding="utf-8").splitlines():
                if line.startswith("btime "):
                    btime = int(line.split()[1])
                    break
            if btime is None:
                return None
            return btime * 1_000_000_000 + (start_ticks * 1_000_000_000) // clk_tck
        except (OSError, ValueError, IndexError):
            return None
    return None


def _is_pid_recycled(pid: int, metadata: dict[str, Any]) -> bool:
    """Return True only when OS creation time proves ``pid`` now belongs to a newer process."""
    current_created_ns = _pid_creation_time_ns(pid)
    if current_created_ns is None:
        return False
    recorded_created_ns = metadata.get("pid_created_ns")
    if isinstance(recorded_created_ns, int) and not isinstance(recorded_created_ns, bool):
        return current_created_ns != recorded_created_ns
    started_at = metadata.get("started_at")
    if isinstance(started_at, str):
        try:
            started_dt = datetime.fromisoformat(started_at)
        except ValueError:
            return False
        if started_dt.tzinfo is not None:
            started_ns = int(started_dt.timestamp() * 1_000_000_000)
            return current_created_ns > started_ns + _PID_RECYCLE_CLOCK_SKEW_NS
    return False


def _pid_alive(pid: int) -> bool | None:
    """Return False only after the operating system proves the process has exited."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        if pid > 0xFFFFFFFF:
            return None
        # SYNCHRONIZE allows a zero-time wait, with no permission to kill or modify it.
        handle = kernel.OpenProcess(0x00100000, False, pid)
        if not handle:
            return False if ctypes.get_last_error() == 87 else None  # invalid PID
        try:
            state = kernel.WaitForSingleObject(handle, 0)
            return False if state == 0 else True if state == 258 else None
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (OSError, OverflowError):
        return None
    return True


def _guard_lock(handle: BinaryIO, *, release: bool = False) -> None:
    handle.seek(0)
    if sys.platform == "win32":
        import msvcrt

        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK if release else msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN if release else fcntl.LOCK_EX | fcntl.LOCK_NB)


def _check_wal(wal: Path | None) -> None:
    if wal is not None and wal.exists():
        raise RuntimeError("unresolved WAL: close writers and inspect recovery before retrying")


def _recover(
    path: Path,
    *,
    wal: Path | None,
    validate_recovery: Callable[[], None] | None,
) -> dict[str, Any] | None:
    try:
        with path.open("rb") as handle:
            original = handle.read(65537)
    except FileNotFoundError:
        return None
    try:
        if len(original) > 65536:
            raise ValueError("oversized metadata")
        metadata = json.loads(original)
        pid = metadata.get("pid") if isinstance(metadata, dict) else None
        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
            raise ValueError("missing or invalid PID")
    except (ValueError, UnicodeError) as exc:
        raise FileExistsError(f"unrecognized operational lock metadata: {path}") from exc
    alive = _pid_alive(pid)
    if alive is not False and not (alive is True and _is_pid_recycled(pid, metadata)):
        raise FileExistsError(f"operational lock owner is active or unknown (PID {pid}): {path}")
    _check_wal(wal)
    if validate_recovery is not None:
        validate_recovery()
    _check_wal(wal)
    now = datetime.now(UTC)
    archive = path.with_name(path.name + ".recovered") / (
        now.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex
    )
    archive.mkdir(parents=True)
    original_path = archive / "original.lock"
    with original_path.open("xb") as handle:
        handle.write(original)
        handle.flush()
        os.fsync(handle.fileno())
    receipt: dict[str, Any] = {
        "lock_path": str(path.resolve()),
        "previous_pid": pid,
        "recovered_at": now.isoformat(),
        "original_lock_path": str(original_path.resolve()),
        "original_lock_sha256": hashlib.sha256(original).hexdigest(),
    }
    with (archive / "receipt.json").open("x", encoding="utf-8") as handle:
        json.dump(receipt, handle, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    # Cooperating callers hold the guard. Also refuse an unexpected manual replacement.
    if path.read_bytes() != original:
        raise FileExistsError(f"operational lock changed during recovery: {path}")
    path.unlink()
    return receipt


@contextmanager
def operational_lock(
    path: Path,
    *,
    wal: Path | None = None,
    validate_recovery: Callable[[], None] | None = None,
) -> Iterator[dict[str, Any] | None]:
    """Hold an OS guard and PID sidecar; archive only proven-dead owners before reuse.

    The guard file is permanent: unlinking it could give contenders different inodes.
    The OS releases its lock on process death. Legacy sidecars require a valid dead PID;
    age, malformed metadata and permission failures never authorize recovery.
    """
    guard = path.with_name(path.name + ".guard")
    with guard.open("a+b", buffering=0) as handle:
        try:
            _guard_lock(handle)
        except OSError as exc:
            raise FileExistsError(f"operational lock is held or unavailable: {path}") from exc
        try:
            _check_wal(wal)
            recovered = _recover(path, wal=wal, validate_recovery=validate_recovery)
            meta_obj: dict[str, Any] = {
                "pid": os.getpid(),
                "started_at": datetime.now(UTC).isoformat(),
                "id": uuid4().hex,
            }
            created_ns = _pid_creation_time_ns(os.getpid())
            if created_ns is not None:
                meta_obj["pid_created_ns"] = created_ns
            metadata = json.dumps(meta_obj).encode("utf-8")
            with path.open("xb") as sidecar:
                sidecar.write(metadata)
                sidecar.flush()
                os.fsync(sidecar.fileno())
            try:
                yield recovered
            finally:
                try:
                    if path.read_bytes() == metadata:
                        path.unlink()
                except FileNotFoundError:
                    pass
        finally:
            _guard_lock(handle, release=True)
