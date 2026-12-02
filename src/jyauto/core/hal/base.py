"""Abstract Hardware/OS Abstraction Layer (HAL) for dual-mode foreground/background automation."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from jyauto.config.models import OperationMode


@dataclass(slots=True)
class WindowInfo:
    """Target game window descriptor."""

    hwnd: int
    title: str
    left: int
    top: int
    width: int
    height: int

    @property
    def is_standard_1080p(self) -> bool:
        return 1900 <= self.width <= 1940 and 1040 <= self.height <= 1100


class CaptureBackend(ABC):
    """Abstract screen/window capture backend."""

    mode: OperationMode

    @abstractmethod
    def grab(self, window: WindowInfo) -> Any:
        """Capture the target window client area as a BGR numpy ndarray (or None if unavailable)."""


class InputBackend(ABC):
    """Abstract keyboard/mouse input backend."""

    mode: OperationMode

    @abstractmethod
    def click(self, window: WindowInfo, x: int, y: int, button: str = "left") -> None:
        """Click at client-area coordinates (x, y)."""

    @abstractmethod
    def move_to(self, window: WindowInfo, x: int, y: int) -> None:
        """Move cursor to client-area coordinates (x, y)."""

    @abstractmethod
    def press_key(self, window: WindowInfo, key: str, hold_ms: int = 50) -> None:
        """Press and release a key (supports letters, digits, F1-F12, Up/Down/Left/Right, Enter, Esc)."""

    @abstractmethod
    def paste_text(self, window: WindowInfo, text: str) -> None:
        """Input Unicode/Chinese text via clipboard paste or WM_CHAR."""


@dataclass(slots=True)
class HALBundle:
    """Active capture + input pair bound to a window and operation mode."""

    mode: OperationMode
    window: WindowInfo
    capture: CaptureBackend
    input: InputBackend
