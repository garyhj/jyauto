"""Phase 1 skeleton tasks for core daily routines (ready for incremental FSM fill-in)."""

from __future__ import annotations

from typing import Any

from jyauto.core.fsm.base import BaseTask, TaskContext, TaskResult, TaskStatus


class TuanlianTask(BaseTask):
    task_id = "tuanlian"
    display_name = "团练"

    def tick(self, ctx: TaskContext, frame: Any) -> TaskResult | None:
        solo = bool(self.params.get("solo_mode", True))
        target = int(self.params.get("target_count", 4) or 4)
        ctx.log("INFO", f"[团练] 骨架运行: solo_mode={solo}, target_count={target} (待接入模板资产)")
        return TaskResult(status=TaskStatus.COMPLETED, message=f"团练骨架完成 ({target}次)")


class ShouyeTask(BaseTask):
    task_id = "shouye"
    display_name = "授业"

    def tick(self, ctx: TaskContext, frame: Any) -> TaskResult | None:
        scene = str(self.params.get("scene", "成都"))
        target = int(self.params.get("target_count", 8) or 8)
        ctx.log("INFO", f"[授业] 骨架运行: scene={scene}, target_count={target} (待接入模板资产)")
        return TaskResult(status=TaskStatus.COMPLETED, message=f"授业骨架完成 ({scene} {target}次)")


class LabiaoTask(BaseTask):
    task_id = "labiao"
    display_name = "拉镖"

    def tick(self, ctx: TaskContext, frame: Any) -> TaskResult | None:
        target = int(self.params.get("target_count", 5) or 5)
        ctx.log("INFO", f"[拉镖] 骨架运行: target_count={target} (待接入模板资产)")
        return TaskResult(status=TaskStatus.COMPLETED, message=f"拉镖骨架完成 ({target}轮)")


class IdleHangTask(BaseTask):
    task_id = "idle_hang"
    display_name = "挂机（自动历练丹）"

    def tick(self, ctx: TaskContext, frame: Any) -> TaskResult | None:
        auto_pill = bool(self.params.get("auto_use_lilian_pill", True))
        ctx.log("INFO", f"[挂机] 骨架运行: auto_use_lilian_pill={auto_pill} (待接入模板资产)")
        return TaskResult(status=TaskStatus.COMPLETED, message="挂机骨架巡检完成")
