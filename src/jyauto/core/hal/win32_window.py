"""Windows HWND enumeration and client-rect helpers with safe non-Windows fallback."""

from __future__ import annotations

import sys

from .base import WindowInfo


def list_windows(title_filter: str = "") -> list[WindowInfo]:
    """Enumerate visible top-level windows matching title_filter (case-insensitive)."""
    if sys.platform != "win32":
        return []

    import win32gui  # type: ignore[import-untyped]

    results: list[WindowInfo] = []
    needle = title_filter.lower().strip()

    def _callback(hwnd: int, _extra: object) -> None:
        if not win32gui.IsWindowVisible(hwnd):
            return
        title = win32gui.GetWindowText(hwnd)
        if not title:
            return
        if needle and needle not in title.lower():
            return
        try:
            left, top, right, bottom = win32gui.GetClientRect(hwnd)
            width, height = right - left, bottom - top
            if width <= 0 or height <= 0:
                return
            screen_left, screen_top = win32gui.ClientToScreen(hwnd, (0, 0))
            results.append(
                WindowInfo(
                    hwnd=hwnd,
                    title=title,
                    left=screen_left,
                    top=screen_top,
                    width=width,
                    height=height,
                )
            )
        except Exception:
            return

    win32gui.EnumWindows(_callback, None)
    return results


def refresh_window_rect(window: WindowInfo) -> WindowInfo:
    """Refresh client-area geometry for a bound HWND on Windows."""
    if sys.platform != "win32" or window.hwnd <= 0:
        return window

    import win32gui  # type: ignore[import-untyped]

    left, top, right, bottom = win32gui.GetClientRect(window.hwnd)
    screen_left, screen_top = win32gui.ClientToScreen(window.hwnd, (0, 0))
    return WindowInfo(
        hwnd=window.hwnd,
        title=win32gui.GetWindowText(window.hwnd) or window.title,
        left=screen_left,
        top=screen_top,
        width=right - left,
        height=bottom - top,
    )
