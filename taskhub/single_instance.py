"""Run-once protection, using Windows named mutexes.

Windows releases a mutex when its process ends, even after a crash, so there is
never a stale lock to clean up. Used by the application and by the launcher.
"""

import ctypes
import hashlib
from ctypes import wintypes

from taskhub.config import data_directory

LAUNCHER_LOCK = "Local\\RTTaskHub.Launcher"

_ERROR_ALREADY_EXISTS = 183
_SYNCHRONIZE = 0x00100000

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.CreateMutexW.restype = wintypes.HANDLE
_kernel32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.OpenMutexW.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


def app_lock() -> str:
    """Return the lock for this data folder, so a test copy can run beside the real one."""
    folder = str(data_directory().absolute()).lower()
    return "Local\\RTTaskHub.App." + hashlib.sha256(folder.encode()).hexdigest()[:16]


def acquire(lock: str) -> bool:
    """Hold the lock until this process ends. Returns False if it is already held."""
    handle = _kernel32.CreateMutexW(None, False, lock)
    if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
        _kernel32.CloseHandle(handle)
        return False
    return True


def is_held(lock: str) -> bool:
    handle = _kernel32.OpenMutexW(_SYNCHRONIZE, False, lock)
    if handle:
        _kernel32.CloseHandle(handle)
    return bool(handle)
