"""Windows foreground (SendInput) and background (PostMessage) input backends."""

from __future__ import annotations

import ctypes
import random
import sys
import time

from jyauto.config.models import OperationMode
from .base import InputBackend, WindowInfo

# Virtual-Key code mapping for common game keys
VK_MAP: dict[str, int] = {
    "esc": 0x1B,
    "enter": 0x0D,
    "space": 0x20,
    "tab": 0x09,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "←": 0x25,
    "↑": 0x26,
    "→": 0x27,
    "↓": 0x28,
    "ctrl": 0x11,
    "shift": 0x10,
    "alt": 0x12,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
    **{str(i): 0x30 + i for i in range(10)},
    **{chr(c): c - 32 for c in range(ord("a"), ord("z") + 1)},
}


def resolve_vk(key: str) -> int:
    normalized = key.strip().lower()
    if normalized not in VK_MAP:
        raise ValueError(f"Unsupported key: {key!r}")
    return VK_MAP[normalized]


class ForegroundInputBackend(InputBackend):
    """Standard Win32 foreground input using SetCursorPos + mouse_event / keybd_event."""

    mode = OperationMode.FOREGROUND

    def __init__(self, jitter_px: int = 1) -> None:
        self.jitter_px = jitter_px

    def _to_screen(self, window: WindowInfo, x: int, y: int) -> tuple[int, int]:
        dx = random.randint(-self.jitter_px, self.jitter_px) if self.jitter_px > 0 else 0
        dy = random.randint(-self.jitter_px, self.jitter_px) if self.jitter_px > 0 else 0
        return window.left + x + dx, window.top + y + dy

    def move_to(self, window: WindowInfo, x: int, y: int) -> None:
        if sys.platform != "win32":
            raise RuntimeError("ForegroundInputBackend requires Windows")
        sx, sy = self._to_screen(window, x, y)
        ctypes.windll.user32.SetCursorPos(sx, sy)

    def click(self, window: WindowInfo, x: int, y: int, button: str = "left") -> None:
        if sys.platform != "win32":
            raise RuntimeError("ForegroundInputBackend requires Windows")
        self.move_to(window, x, y)
        time.sleep(random.uniform(0.015, 0.035))
        if button == "right":
            down_flag, up_flag = 0x0008, 0x0010
        else:
            down_flag, up_flag = 0x0002, 0x0004
        ctypes.windll.user32.mouse_event(down_flag, 0, 0, 0, 0)
        time.sleep(random.uniform(0.025, 0.055))
        ctypes.windll.user32.mouse_event(up_flag, 0, 0, 0, 0)

    def press_key(self, window: WindowInfo, key: str, hold_ms: int = 50) -> None:
        if sys.platform != "win32":
            raise RuntimeError("ForegroundInputBackend requires Windows")
        vk = resolve_vk(key)
        scan = ctypes.windll.user32.MapVirtualKeyW(vk, 0)
        ctypes.windll.user32.keybd_event(vk, scan, 0, 0)
        time.sleep(max(hold_ms, 15) / 1000.0)
        ctypes.windll.user32.keybd_event(vk, scan, 0x0002, 0)

    def paste_text(self, window: WindowInfo, text: str) -> None:
        if sys.platform != "win32":
            raise RuntimeError("ForegroundInputBackend requires Windows")
        import win32clipboard  # type: ignore[import-untyped]
        import win32con  # type: ignore[import-untyped]

        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
        finally:
            win32clipboard.CloseClipboard()

        # Send Ctrl+V
        ctrl_vk = resolve_vk("ctrl")
        v_vk = resolve_vk("v")
        ctypes.windll.user32.keybd_event(ctrl_vk, 0, 0, 0)
        time.sleep(0.02)
        ctypes.windll.user32.keybd_event(v_vk, 0, 0, 0)
        time.sleep(0.03)
        ctypes.windll.user32.keybd_event(v_vk, 0, 0x0002, 0)
        ctypes.windll.user32.keybd_event(ctrl_vk, 0, 0x0002, 0)


class BackgroundInputBackend(InputBackend):
    """Experimental Win32 background input using PostMessage to bound HWND."""

    mode = OperationMode.BACKGROUND

    def _lparam_pos(self, x: int, y: int) -> int:
        return ((y & 0xFFFF) << 16) | (x & 0xFFFF)

    def move_to(self, window: WindowInfo, x: int, y: int) -> None:
        if sys.platform != "win32":
            raise RuntimeError("BackgroundInputBackend requires Windows")
        import win32api  # type: ignore[import-untyped]
        import win32con  # type: ignore[import-untyped]

        win32api.PostMessage(window.hwnd, win32con.WM_MOUSEMOVE, 0, self._lparam_pos(x, y))

    def click(self, window: WindowInfo, x: int, y: int, button: str = "left") -> None:
        if sys.platform != "win32":
            raise RuntimeError("BackgroundInputBackend requires Windows")
        import win32api  # type: ignore[import-untyped]
        import win32con  # type: ignore[import-untyped]

        lparam = self._lparam_pos(x, y)
        self.move_to(window, x, y)
        if button == "right":
            win32api.PostMessage(window.hwnd, win32con.WM_RBUTTONDOWN, win32con.MK_RBUTTON, lparam)
            time.sleep(0.03)
            win32api.PostMessage(window.hwnd, win32con.WM_RBUTTONUP, 0, lparam)
        else:
            win32api.PostMessage(window.hwnd, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lparam)
            time.sleep(0.03)
            win32api.PostMessage(window.hwnd, win32con.WM_LBUTTONUP, 0, lparam)

    def press_key(self, window: WindowInfo, key: str, hold_ms: int = 50) -> None:
        if sys.platform != "win32":
            raise RuntimeError("BackgroundInputBackend requires Windows")
        import win32api  # type: ignore[import-untyped]
        import win32con  # type: ignore[import-untyped]

        vk = resolve_vk(key)
        scan = ctypes.windll.user32.MapVirtualKeyW(vk, 0)
        lparam_down = 1 | (scan << 16)
        lparam_up = 1 | (scan << 16) | (1 << 30) | (1 << 31)
        win32api.PostMessage(window.hwnd, win32con.WM_KEYDOWN, vk, lparam_down)
        time.sleep(max(hold_ms, 15) / 1000.0)
        win32api.PostMessage(window.hwnd, win32con.WM_KEYUP, vk, lparam_up)

    def paste_text(self, window: WindowInfo, text: str) -> None:
        if sys.platform != "win32":
            raise RuntimeError("BackgroundInputBackend requires Windows")
        import win32api  # type: ignore[import-untyped]
        import win32con  # type: ignore[import-untyped]

        for ch in text:
            win32api.PostMessage(window.hwnd, win32con.WM_CHAR, ord(ch), 0)
            time.sleep(0.01)
