"""Mock/Replay HAL backends for offline testing and Linux/CI verification."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from jyauto.config.models import OperationMode
from .base import CaptureBackend, InputBackend, WindowInfo


class MockCaptureBackend(CaptureBackend):
    """Returns preloaded frames or None for deterministic offline tests."""

    mode = OperationMode.MOCK

    def __init__(self, frames: list[Any] | None = None) -> None:
        self._frames = list(frames or [])
        self.grab_count = 0

    def grab(self, window: WindowInfo) -> Any:
        self.grab_count += 1
        if not self._frames:
            return None
        idx = min(self.grab_count - 1, len(self._frames) - 1)
        return self._frames[idx]


@dataclass
class MockInputBackend(InputBackend):
    """Records all input actions for assertions."""

    mode: OperationMode = OperationMode.MOCK
    actions: list[tuple[str, Any]] = field(default_factory=list)

    def move_to(self, window: WindowInfo, x: int, y: int) -> None:
        self.actions.append(("move_to", (x, y)))

    def click(self, window: WindowInfo, x: int, y: int, button: str = "left") -> None:
        self.actions.append(("click", (x, y, button)))

    def press_key(self, window: WindowInfo, key: str, hold_ms: int = 50) -> None:
        self.actions.append(("press_key", (key, hold_ms)))

    def paste_text(self, window: WindowInfo, text: str) -> None:
        self.actions.append(("paste_text", text))
