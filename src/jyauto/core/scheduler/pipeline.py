"""Plan Pipeline Scheduler executing ordered PlanSteps with policy-driven routing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from jyauto.config.models import PlanStep, StepActionPolicy
from jyauto.core.fsm.base import BaseTask, TaskContext, TaskResult, TaskStatus
from jyauto.core.watchdog.guard import GlobalWatchdog


@dataclass(slots=True)
class StepExecutionRecord:
    step_id: str
    task_id: str
    result: TaskResult


class PlanRunner:
    """Executes enabled steps in ProfileConfig.plan sequentially with policy routing."""

    def __init__(
        self,
        task_factory: Callable[[str, dict], BaseTask],
        watchdog: GlobalWatchdog | None = None,
    ) -> None:
        self._task_factory = task_factory
        self.watchdog = watchdog or GlobalWatchdog()

    def _resolve_policy(self, step: PlanStep, status: TaskStatus) -> StepActionPolicy:
        if status == TaskStatus.COMPLETED:
            return step.on_finish
        if status == TaskStatus.EXHAUSTED:
            return step.on_exhausted
        if status == TaskStatus.FAILED:
            return step.on_error
        return StepActionPolicy.STOP

    def run_plan(
        self,
        ctx: TaskContext,
        steps: list[PlanStep] | None = None,
        on_step_start: Callable[[int, int, PlanStep], None] | None = None,
    ) -> list[StepExecutionRecord]:
        enabled_steps = [s for s in (steps if steps is not None else ctx.profile.plan) if s.enabled]
        records: list[StepExecutionRecord] = []
        if not enabled_steps:
            ctx.log("WARN", "[计划引擎] 当前没有已启用的任务步骤")
            return records

        self.watchdog.reset_counters()
        idx = 0
        total = len(enabled_steps)

        while idx < total and not ctx.stop_event.is_set():
            step = enabled_steps[idx]
            if on_step_start:
                on_step_start(idx + 1, total, step)

            ctx.log("INFO", f"[计划引擎] 开始步骤 {idx + 1}/{total}: {step.display_name} ({step.task})")
            try:
                task = self._task_factory(step.task, step.params)
            except KeyError as exc:
                result = TaskResult(
                    status=TaskStatus.FAILED,
                    message=f"未注册的任务类型: {step.task} ({exc})",
                    error_code="ERR_UNKNOWN_TASK",
                )
            else:
                result = task.run(ctx, pre_tick_hook=self.watchdog.pre_tick)

            records.append(StepExecutionRecord(step_id=step.id, task_id=step.task, result=result))

            if result.status == TaskStatus.STOPPED or ctx.stop_event.is_set():
                ctx.log("WARN", "[计划引擎] 计划已停止")
                break

            policy = self._resolve_policy(step, result.status)
            if policy == StepActionPolicy.NEXT:
                idx += 1
            elif policy == StepActionPolicy.LOOP:
                idx = 0
                ctx.log("INFO", "[计划引擎] 触发循环策略，回到计划第 1 步")
            elif policy in (StepActionPolicy.STOP, StepActionPolicy.STOP_AND_ALERT):
                level = "ERROR" if policy == StepActionPolicy.STOP_AND_ALERT else "INFO"
                ctx.log(level, f"[计划引擎] 按策略 {policy.value} 终止计划 ({result.message})")
                break

        return records
