"""Dual-mode HAL factory switching between foreground, background, and mock backends."""

from __future__ import annotations

from jyauto.config.models import OperationMode
from .base import HALBundle, WindowInfo
from .mock_backend import MockCaptureBackend, MockInputBackend
from .win32_capture import BackgroundCaptureBackend, ForegroundCaptureBackend
from .win32_input import BackgroundInputBackend, ForegroundInputBackend


def create_hal(mode: OperationMode, window: WindowInfo) -> HALBundle:
    """Instantiate a capture + input HAL bundle for the requested operation mode."""
    if mode == OperationMode.FOREGROUND:
        return HALBundle(
            mode=mode,
            window=window,
            capture=ForegroundCaptureBackend(),
            input=ForegroundInputBackend(),
        )
    if mode == OperationMode.BACKGROUND:
        return HALBundle(
            mode=mode,
            window=window,
            capture=BackgroundCaptureBackend(),
            input=BackgroundInputBackend(),
        )
    if mode == OperationMode.MOCK:
        return HALBundle(
            mode=mode,
            window=window,
            capture=MockCaptureBackend(),
            input=MockInputBackend(),
        )
    raise ValueError(f"Unsupported operation mode: {mode}")
