"""Named-state Finite State Machine (FSM) base class with timeouts, NOT_IMPLEMENTED status, and failure snapshots."""

from __future__ import annotations

import json
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Callable

from jyauto.config.models import ProfileConfig
from jyauto.core.hal.base import HALBundle
from jyauto.core.vision.matcher import VisionEngine, imwrite_unicode


class TaskStatus(str, Enum):
    COMPLETED = "completed"
    EXHAUSTED = "exhausted"            # e.g. stamina depleted / daily cap reached -> allow pipeline to continue
    NOT_IMPLEMENTED = "not_implemented"  # skeleton stub -> never falsely report COMPLETED
    FAILED = "failed"                  # critical error -> stop & alert
    STOPPED = "stopped"                # user requested stop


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
    snapshots_dir: Path | None = None


class BaseTask(ABC):
    """Base class for all named-state automation tasks."""

    task_id: str = "base"
    display_name: str = "基础任务"
    state_timeout_sec: float = 120.0
    max_duration_sec: float = 0.0  # 0 = unlimited total task runtime

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params: dict[str, Any] = dict(params or {})
        self.state: str = "INIT"
        self._state_entered_at: float = time.monotonic()
        self._task_started_at: float = self._state_entered_at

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

    def task_elapsed(self) -> float:
        return time.monotonic() - self._task_started_at

    def _save_failure_snapshot(self, ctx: TaskContext, frame: Any, result: TaskResult) -> None:
        """Persist failure context JSON (and PNG frame if available) for offline replay debugging."""
        if ctx.snapshots_dir is None:
            return
        try:
            ctx.snapshots_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            stem = f"failure_{self.task_id}_{stamp}"

            image_saved = False
            if frame is not None and hasattr(frame, "shape"):
                image_saved = imwrite_unicode(ctx.snapshots_dir / f"{stem}.png", frame)

            meta = {
                "timestamp": stamp,
                "task_id": self.task_id,
                "state": self.state,
                "status": result.status.value,
                "error_code": result.error_code,
                "message": result.message,
                "mode": ctx.hal.mode.value,
                "params": self.params,
                "image_saved": image_saved,
            }
            (ctx.snapshots_dir / f"{stem}.json").write_text(
                json.dumps(meta, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    @abstractmethod
    def tick(self, ctx: TaskContext, frame: Any) -> TaskResult | None:
        """Execute a single FSM step. Return TaskResult to finish, or None to keep running."""

    def run(
        self,
        ctx: TaskContext,
        pre_tick_hook: Callable[[TaskContext, Any], TaskResult | None] | None = None,
    ) -> TaskResult:
        """Run the FSM loop with pause/stop handling, state & task timeouts, and failure snapshots."""
        now = time.monotonic()
        self._state_entered_at = now
        self._task_started_at = now
        last_frame: Any = None
        ctx.log("INFO", f"[{self.display_name}] 任务启动 (模式: {ctx.hal.mode.value})")

        try:
            while not ctx.stop_event.is_set():
                if ctx.pause_event.is_set():
                    time.sleep(0.1)
                    continue

                if self.max_duration_sec > 0 and self.task_elapsed() > self.max_duration_sec:
                    msg = f"任务总运行时间超过上限 ({self.max_duration_sec:.0f}s)"
                    ctx.log("ERROR", f"[{self.display_name}] {msg}")
                    res = TaskResult(status=TaskStatus.FAILED, message=msg, error_code="ERR_TASK_TIMEOUT")
                    self._save_failure_snapshot(ctx, last_frame, res)
                    return res

                if self.state_elapsed() > self.state_timeout_sec:
                    msg = f"状态 {self.state} 超时 ({self.state_timeout_sec:.0f}s)"
                    ctx.log("ERROR", f"[{self.display_name}] {msg}")
                    res = TaskResult(status=TaskStatus.FAILED, message=msg, error_code="ERR_STATE_TIMEOUT")
                    self._save_failure_snapshot(ctx, last_frame, res)
                    return res

                frame = ctx.hal.capture.grab(ctx.hal.window)
                last_frame = frame

                if pre_tick_hook is not None:
                    guard_result = pre_tick_hook(ctx, frame)
                    if guard_result is not None:
                        if guard_result.status == TaskStatus.FAILED:
                            self._save_failure_snapshot(ctx, frame, guard_result)
                        return guard_result

                result = self.tick(ctx, frame)
                if result is not None:
                    if result.status == TaskStatus.FAILED:
                        self._save_failure_snapshot(ctx, frame, result)
                    level = "WARN" if result.status == TaskStatus.NOT_IMPLEMENTED else "INFO"
                    ctx.log(level, f"[{self.display_name}] 任务结束: {result.status.value} - {result.message}")
                    return result

                if ctx.tick_interval_sec > 0:
                    time.sleep(ctx.tick_interval_sec)

            ctx.log("WARN", f"[{self.display_name}] 收到停止信号")
            return TaskResult(status=TaskStatus.STOPPED, message="用户手动停止")
        except Exception as exc:
            ctx.log("ERROR", f"[{self.display_name}] 未捕获异常: {type(exc).__name__}: {exc}")
            res = TaskResult(
                status=TaskStatus.FAILED,
                message=f"{type(exc).__name__}: {exc}",
                error_code="ERR_UNHANDLED_EXCEPTION",
            )
            self._save_failure_snapshot(ctx, last_frame, res)
            return res
