"""Windows foreground (MSS) and background (PrintWindow/BitBlt) capture backends."""

from __future__ import annotations

import ctypes
import sys
import threading
from typing import Any

from jyauto.config.models import OperationMode
from .base import CaptureBackend, WindowInfo


class ForegroundCaptureBackend(CaptureBackend):
    """High-compatibility foreground screen capture reusing a thread-local mss instance."""

    mode = OperationMode.FOREGROUND

    def __init__(self) -> None:
        self._local = threading.local()

    def _get_sct(self) -> Any:
        sct = getattr(self._local, "sct", None)
        if sct is None:
            import mss  # type: ignore[import-untyped]

            sct = mss.mss()
            self._local.sct = sct
        return sct

    def grab(self, window: WindowInfo) -> Any:
        if sys.platform != "win32":
            raise RuntimeError("ForegroundCaptureBackend requires Windows")

        import numpy as np  # type: ignore[import-untyped]

        region = {
            "left": window.left,
            "top": window.top,
            "width": window.width,
            "height": window.height,
        }
        sct = self._get_sct()
        shot = sct.grab(region)
        frame = np.asarray(shot, dtype=np.uint8)
        return frame[:, :, :3].copy()  # BGRA -> BGR


class BackgroundCaptureBackend(CaptureBackend):
    """Experimental background window capture using PrintWindow (PW_RENDERFULLCONTENT)."""

    mode = OperationMode.BACKGROUND

    def grab(self, window: WindowInfo) -> Any:
        if sys.platform != "win32":
            raise RuntimeError("BackgroundCaptureBackend requires Windows")

        import numpy as np  # type: ignore[import-untyped]
        import win32gui  # type: ignore[import-untyped]
        import win32ui  # type: ignore[import-untyped]

        hwnd = window.hwnd
        width, height = window.width, window.height
        hwnd_dc = win32gui.GetWindowDC(hwnd)
        mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
        save_dc = mfc_dc.CreateCompatibleDC()
        bitmap = win32ui.CreateBitmap()
        bitmap.CreateCompatibleBitmap(mfc_dc, width, height)
        save_dc.SelectObject(bitmap)

        try:
            # PW_CLIENTONLY (0x1) | PW_RENDERFULLCONTENT (0x2)
            result = ctypes.windll.user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), 3)
            if result == 0:
                return None
            raw = bitmap.GetBitmapBits(True)
            img = np.frombuffer(raw, dtype=np.uint8).reshape((height, width, 4))
            return img[:, :, :3].copy()  # BGRA -> BGR
        finally:
            win32gui.DeleteObject(bitmap.GetHandle())
            save_dc.DeleteDC()
            mfc_dc.DeleteDC()
            win32gui.ReleaseDC(hwnd, hwnd_dc)
