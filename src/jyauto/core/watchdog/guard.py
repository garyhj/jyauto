"""Global watchdog with throttled popup checks, circuit breaker, and death-wait protection."""

from __future__ import annotations

import time
from collections import deque
from typing import Any

from jyauto.core.fsm.base import TaskContext, TaskResult, TaskStatus


class GlobalWatchdog:
    """Runs before every FSM tick to handle popups (throttled), deaths, and safety limits."""

    def __init__(
        self,
        popup_window_sec: float = 10.0,
        popup_check_interval_sec: float = 0.5,
    ) -> None:
        self.death_count: int = 0
        self.popup_window_sec = popup_window_sec
        self.popup_check_interval_sec = popup_check_interval_sec
        self._last_popup_check: float = 0.0
        self._popup_timestamps: deque[float] = deque()

    def reset_counters(self) -> None:
        self.death_count = 0
        self._last_popup_check = 0.0
        self._popup_timestamps.clear()

    def record_death(self, ctx: TaskContext, skip_wait: bool = False) -> TaskResult | None:
        self.death_count += 1
        max_deaths = ctx.profile.global_settings.death_max_count
        wait_sec = ctx.profile.global_settings.death_wait_seconds
        ctx.log("WARN", f"[全局守卫] 角色死亡 {self.death_count}/{max_deaths} 次")
        if self.death_count >= max_deaths:
            msg = f"角色死亡达到上限 ({self.death_count}/{max_deaths})，自动停止任务"
            ctx.log("ERROR", f"[全局守卫] {msg}")
            return TaskResult(
                status=TaskStatus.FAILED,
                message=msg,
                error_code="ERR_DEATH_LIMIT_REACHED",
            )
        if not skip_wait and wait_sec > 0:
            ctx.log("INFO", f"[全局守卫] 死亡后等待 {wait_sec} 秒复活缓冲...")
            ctx.stop_event.wait(timeout=wait_sec)
        return None

    def record_popup_close(self, ctx: TaskContext) -> TaskResult | None:
        now = time.monotonic()
        self._popup_timestamps.append(now)
        while self._popup_timestamps and (now - self._popup_timestamps[0]) > self.popup_window_sec:
            self._popup_timestamps.popleft()

        limit = ctx.profile.global_settings.popup_circuit_breaker_limit
        if len(self._popup_timestamps) >= limit:
            msg = f"{self.popup_window_sec:.0f}秒内连续关闭弹窗 {limit} 次仍未消失，触发熔断停止"
            ctx.log("ERROR", f"[全局守卫] {msg}")
            return TaskResult(
                status=TaskStatus.FAILED,
                message=msg,
                error_code="ERR_POPUP_CIRCUIT_BREAKER",
            )
        return None

    def pre_tick(self, ctx: TaskContext, frame: Any) -> TaskResult | None:
        """Inspect current frame for global interrupts (throttled popups + per-tick death check)."""
        if frame is None:
            return None

        settings = ctx.profile.global_settings
        now = time.monotonic()

        if settings.auto_close_popup and (now - self._last_popup_check) >= self.popup_check_interval_sec:
            self._last_popup_check = now
            match = ctx.vision.find_any_template(
                frame,
                ["common/popup_close.png"],
                roi_name="popup_close_area",
                threshold=0.88,
            )
            if match is not None:
                ctx.log("INFO", "[全局守卫] 检测到遮挡弹窗，自动关闭")
                ctx.hal.input.click(ctx.hal.window, match.center_x, match.center_y)
                return self.record_popup_close(ctx)

        death_match = ctx.vision.find_any_template(
            frame,
            ["common/revive_nearby.png"],
            roi_name="full_screen",
            threshold=0.85,
        )
        if death_match is not None:
            ctx.hal.input.click(ctx.hal.window, death_match.center_x, death_match.center_y)
            return self.record_death(ctx)

        return None
