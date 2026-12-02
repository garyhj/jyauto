"""Unimplemented skeleton tasks that honestly report NOT_IMPLEMENTED instead of faking COMPLETED."""

from __future__ import annotations

from typing import Any

from jyauto.core.fsm.base import BaseTask, TaskContext, TaskResult, TaskStatus


class _UnimplementedStubTask(BaseTask):
    def tick(self, ctx: TaskContext, frame: Any) -> TaskResult | None:
        msg = f"{self.display_name} 尚未接入完整视觉状态机（开发中）"
        ctx.log("WARN", f"[{self.display_name}] {msg}")
        return TaskResult(
            status=TaskStatus.NOT_IMPLEMENTED,
            message=msg,
            error_code="ERR_TASK_NOT_IMPLEMENTED",
        )


class TuanlianTask(_UnimplementedStubTask):
    task_id = "tuanlian"
    display_name = "团练"


class ShouyeTask(_UnimplementedStubTask):
    task_id = "shouye"
    display_name = "授业"


class LabiaoTask(_UnimplementedStubTask):
    task_id = "labiao"
    display_name = "拉镖"


class IdleHangTask(_UnimplementedStubTask):
    task_id = "idle_hang"
    display_name = "挂机（自动历练丹）"
