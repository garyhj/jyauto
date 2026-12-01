"""Named-state Finite State Machine (FSM) base class with timeout and error boundaries."""

from __future__ import annotations

import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

from jyauto.config.models import ProfileConfig
from jyauto.core.hal.base import HALBundle
from jyauto.core.vision.matcher import VisionEngine


class TaskStatus(str, Enum):
    COMPLETED = "completed"
    EXHAUSTED = "exhausted"  # e.g. stamina depleted / daily cap reached -> allow pipeline to continue
    FAILED = "failed"        # critical error -> stop & alert
    STOPPED = "stopped"      # user requested stop


@dataclass(slots=True)
class TaskResult:
    status: TaskStatus
    message: str = ""
    error_code: str = ""
    metrics: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class TaskContext:
    """Shared runtime context passed to every FSM tick."""

    profile: ProfileConfig
    hal: HALBundle
    vision: VisionEngine
    stop_event: threading.Event
    pause_event: threading.Event
    log: Callable[[str, str], None]  # (level, message)
    on_state_change: Callable[[str, str], None] | None = None
    tick_interval_sec: float = 0.2


class BaseTask(ABC):
    """Base class for all named-state automation tasks."""

    task_id: str = "base"
    display_name: str = "基础任务"
    state_timeout_sec: float = 120.0

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params: dict[str, Any] = dict(params or {})
        self.state: str = "INIT"
        self._state_entered_at: float = time.monotonic()

    def transition(self, new_state: str, ctx: TaskContext, reason: str = "") -> None:
        if new_state != self.state:
            old = self.state
            self.state = new_state
            self._state_entered_at = time.monotonic()
            suffix = f" ({reason})" if reason else ""
            ctx.log("INFO", f"[{self.display_name}] 状态切换: {old} -> {new_state}{suffix}")
            if ctx.on_state_change:
                ctx.on_state_change(self.task_id, new_state)

    def state_elapsed(self) -> float:
        return time.monotonic() - self._state_entered_at

    @abstractmethod
    def tick(self, ctx: TaskContext, frame: Any) -> TaskResult | None:
        """Execute a single FSM step. Return TaskResult to finish, or None to keep running."""

    def run(
        self,
        ctx: TaskContext,
        pre_tick_hook: Callable[[TaskContext, Any], TaskResult | None] | None = None,
    ) -> TaskResult:
        """Run the FSM loop with pause/stop handling, timeout guard, and exception boundary."""
        self._state_entered_at = time.monotonic()
        ctx.log("INFO", f"[{self.display_name}] 任务启动 (模式: {ctx.hal.mode.value})")

        try:
            while not ctx.stop_event.is_set():
                if ctx.pause_event.is_set():
                    time.sleep(0.1)
                    continue

                if self.state_elapsed() > self.state_timeout_sec:
                    msg = f"状态 {self.state} 超时 ({self.state_timeout_sec:.0f}s)"
                    ctx.log("ERROR", f"[{self.display_name}] {msg}")
                    return TaskResult(
                        status=TaskStatus.FAILED,
                        message=msg,
                        error_code="ERR_STATE_TIMEOUT",
                    )

                frame = ctx.hal.capture.grab(ctx.hal.window)

                if pre_tick_hook is not None:
                    guard_result = pre_tick_hook(ctx, frame)
                    if guard_result is not None:
                        return guard_result

                result = self.tick(ctx, frame)
                if result is not None:
                    ctx.log("INFO", f"[{self.display_name}] 任务结束: {result.status.value} - {result.message}")
                    return result

                time.sleep(ctx.tick_interval_sec)

            ctx.log("WARN", f"[{self.display_name}] 收到停止信号")
            return TaskResult(status=TaskStatus.STOPPED, message="用户手动停止")
        except Exception as exc:
            ctx.log("ERROR", f"[{self.display_name}] 未捕获异常: {type(exc).__name__}: {exc}")
            return TaskResult(
                status=TaskStatus.FAILED,
                message=f"{type(exc).__name__}: {exc}",
                error_code="ERR_UNHANDLED_EXCEPTION",
            )
