"""Native Win32 global hotkey manager for PySide6 (F6 Start / F7 Stop / F8 Pause)."""

from __future__ import annotations

import ctypes
import sys
from typing import Callable

from jyauto.core.hal.win32_input import resolve_vk

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312


def parse_hotkey(spec: str) -> tuple[int, int]:
    """Parse hotkey string like 'F6' or 'Ctrl+F7' into (modifiers, vk_code)."""
    parts = [p.strip().lower() for p in spec.split("+") if p.strip()]
    if not parts:
        raise ValueError(f"Invalid hotkey spec: {spec!r}")
    mods = MOD_NOREPEAT
    key_token = parts[-1]
    for mod in parts[:-1]:
        if mod in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif mod == "alt":
            mods |= MOD_ALT
        elif mod == "shift":
            mods |= MOD_SHIFT
        else:
            raise ValueError(f"Unknown hotkey modifier: {mod!r}")
    return mods, resolve_vk(key_token)


class Win32GlobalHotkeyManager:
    """Registers system-wide Windows hotkeys and dispatches callbacks via Qt native event filter."""

    def __init__(self) -> None:
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._next_id = 100
        self._filter: object | None = None

    def register(self, spec: str, callback: Callable[[], None]) -> bool:
        """Register a global hotkey. Returns False on non-Windows or if already taken."""
        if sys.platform != "win32":
            return False
        mods, vk = parse_hotkey(spec)
        hotkey_id = self._next_id
        self._next_id += 1
        ok = bool(ctypes.windll.user32.RegisterHotKey(None, hotkey_id, mods, vk))
        if ok:
            self._callbacks[hotkey_id] = callback
        return ok

    def install_qt_filter(self, app: object) -> None:
        """Install a QAbstractNativeEventFilter onto QApplication to receive WM_HOTKEY."""
        if sys.platform != "win32":
            return
        import ctypes.wintypes as wintypes
        from PySide6.QtCore import QAbstractNativeEventFilter

        callbacks = self._callbacks

        class _HotkeyEventFilter(QAbstractNativeEventFilter):
            def nativeEventFilter(self, event_type: bytes, message: object) -> tuple[bool, int]:
                if event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                    try:
                        msg = wintypes.MSG.from_address(int(message))  # type: ignore[arg-type]
                        if msg.message == WM_HOTKEY:
                            cb = callbacks.get(int(msg.wParam))
                            if cb is not None:
                                cb()
                                return True, 0
                    except Exception:
                        return False, 0
                return False, 0

        self._filter = _HotkeyEventFilter()
        app.installNativeEventFilter(self._filter)  # type: ignore[attr-defined]

    def unregister_all(self) -> None:
        if sys.platform != "win32":
            return
        for hotkey_id in list(self._callbacks):
            ctypes.windll.user32.UnregisterHotKey(None, hotkey_id)
        self._callbacks.clear()
