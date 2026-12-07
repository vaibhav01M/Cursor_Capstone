"""Process identity for leases: owner is ``pid:start``. Dead owners expire immediately."""

from __future__ import annotations

import os
import sys
import time

START = int(time.time())
OWNER = f"{os.getpid()}:{START}"


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def owner_alive(owner: str | None) -> bool:
    """True if the lease owner is this process or another process that is still running."""
    if not owner:
        return False
    if owner == OWNER:
        return True
    try:
        pid_s, _ = owner.split(":", 1)
        pid = int(pid_s)
    except ValueError:
        return False
    if pid == os.getpid():
        return False  # same pid, different start: an earlier instance of this process
    return pid_alive(pid)
