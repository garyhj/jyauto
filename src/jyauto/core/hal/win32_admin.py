"""Windows administrator privilege detection helper (prevents UIPI input blocking)."""

from __future__ import annotations

import ctypes
import sys


def is_admin() -> bool:
    """Return True if running with elevated Administrator privileges on Windows (or on non-Windows)."""
    if sys.platform != "win32":
        return True
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False
