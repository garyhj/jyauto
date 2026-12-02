"""Core unit tests for jyauto config, dual-mode HAL, ROI mapping, FSM, watchdog, snapshots, and PlanRunner."""

from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

from jyauto.config.models import OperationMode, PlanStep, ProfileConfig, StepActionPolicy
from jyauto.core.fsm.base import BaseTask, TaskContext, TaskResult, TaskStatus
from jyauto.core.hal.base import WindowInfo
from jyauto.core.hal.factory import create_hal
from jyauto.core.scheduler.pipeline import PlanRunner
from jyauto.core.vision.matcher import VisionEngine
from jyauto.core.vision.roi import ROIRegistry
from jyauto.core.watchdog.guard import GlobalWatchdog
from jyauto.tasks import build_default_registry

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class _CompletedTask(BaseTask):
    task_id = "mock_ok"
    display_name = "正常完成模拟"

    def tick(self, ctx: TaskContext, frame: Any) -> TaskResult | None:
        return TaskResult(status=TaskStatus.COMPLETED, message="完成")


class _ExhaustedTask(BaseTask):
    task_id = "mock_exhausted"
    display_name = "体力耗尽模拟"

    def tick(self, ctx: TaskContext, frame: Any) -> TaskResult | None:
        return TaskResult(status=TaskStatus.EXHAUSTED, message="体力不足，继续下一步")


class _FailedTask(BaseTask):
    task_id = "mock_failed"
    display_name = "致命异常模拟"

    def tick(self, ctx: TaskContext, frame: Any) -> TaskResult | None:
        return TaskResult(status=TaskStatus.FAILED, message="种子不足", error_code="ERR_NO_SEED")


class TestJYAutoCore(unittest.TestCase):
    def test_load_default_profile(self) -> None:
        profile = ProfileConfig.load(PROJECT_ROOT / "configs" / "default_profile.json")
        self.assertEqual(profile.operation_mode, OperationMode.FOREGROUND)
        self.assertGreaterEqual(len(profile.plan), 4)
        self.assertEqual(profile.global_settings.death_max_count, 10)
        enabled = [s.task for s in profile.plan if s.enabled]
        self.assertEqual(enabled, ["auto_qte"])

    def test_window_1080p_exact_bounds(self) -> None:
        self.assertTrue(WindowInfo(1, "1080p", 0, 0, 1920, 1080).is_standard_1080p)
        self.assertFalse(WindowInfo(2, "2K", 0, 0, 2560, 1440).is_standard_1080p)
        self.assertFalse(WindowInfo(3, "720p", 0, 0, 1280, 720).is_standard_1080p)

    def test_roi_resolution_scaling(self) -> None:
        registry = ROIRegistry.load(PROJECT_ROOT / "assets" / "roi" / "default_roi.json")
        roi_1080 = registry.resolve("qte_bar", 1920, 1080)
        roi_1440 = registry.resolve("qte_bar", 2560, 1440)
        self.assertGreater(roi_1080.width, 0)
        self.assertGreater(roi_1440.width, roi_1080.width)

    def test_dual_mode_hal_factory(self) -> None:
        win = WindowInfo(hwnd=12345, title="九阴真经", left=0, top=0, width=1920, height=1080)
        for mode in (OperationMode.FOREGROUND, OperationMode.BACKGROUND, OperationMode.MOCK):
            hal = create_hal(mode, win)
            self.assertEqual(hal.mode, mode)
            self.assertEqual(hal.capture.mode, mode)
            self.assertEqual(hal.input.mode, mode)

    def test_stubs_report_not_implemented(self) -> None:
        profile = ProfileConfig(operation_mode=OperationMode.MOCK)
        win = WindowInfo(hwnd=0, title="Mock", left=0, top=0, width=1920, height=1080)
        ctx = TaskContext(
            profile=profile,
            hal=create_hal(OperationMode.MOCK, win),
            vision=VisionEngine(PROJECT_ROOT / "assets" / "templates"),
            stop_event=threading.Event(),
            pause_event=threading.Event(),
            log=lambda _lvl, _msg: None,
            tick_interval_sec=0.0,
        )
        registry = build_default_registry()
        for stub_id in ("tuanlian", "shouye", "labiao", "idle_hang"):
            res = registry.create(stub_id).run(ctx)
            self.assertEqual(res.status, TaskStatus.NOT_IMPLEMENTED)
            self.assertEqual(res.error_code, "ERR_TASK_NOT_IMPLEMENTED")

    def test_plan_runner_routing_and_failure_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = ProfileConfig(
                operation_mode=OperationMode.MOCK,
                plan=[
                    PlanStep(id="s0", task="mock_ok", enabled=True, on_finish=StepActionPolicy.NEXT),
                    PlanStep(id="s1", task="mock_exhausted", enabled=True, on_exhausted=StepActionPolicy.NEXT),
                    PlanStep(id="s2", task="mock_failed", enabled=True, on_error=StepActionPolicy.STOP_AND_ALERT),
                    PlanStep(id="s3", task="mock_ok", enabled=True),
                ],
            )
            win = WindowInfo(hwnd=0, title="Mock", left=0, top=0, width=1920, height=1080)
            ctx = TaskContext(
                profile=profile,
                hal=create_hal(OperationMode.MOCK, win),
                vision=VisionEngine(PROJECT_ROOT / "assets" / "templates"),
                stop_event=threading.Event(),
                pause_event=threading.Event(),
                log=lambda _lvl, _msg: None,
                tick_interval_sec=0.0,
                snapshots_dir=Path(tmp) / "snapshots",
            )
            registry = build_default_registry()
            registry.register(_CompletedTask)
            registry.register(_ExhaustedTask)
            registry.register(_FailedTask)

            runner = PlanRunner(task_factory=registry.create)
            records = runner.run_plan(ctx)

            self.assertEqual([r.step_id for r in records], ["s0", "s1", "s2"])
            self.assertEqual(records[0].result.status, TaskStatus.COMPLETED)
            self.assertEqual(records[1].result.status, TaskStatus.EXHAUSTED)
            self.assertEqual(records[2].result.status, TaskStatus.FAILED)

            # Verify failure snapshot JSON was persisted for s2
            snap_files = list((Path(tmp) / "snapshots").glob("failure_mock_failed_*.json"))
            self.assertEqual(len(snap_files), 1)

    def test_plan_runner_loop_upper_bound(self) -> None:
        profile = ProfileConfig(
            operation_mode=OperationMode.MOCK,
            plan=[
                PlanStep(id="s_loop", task="mock_ok", enabled=True, on_finish=StepActionPolicy.LOOP),
            ],
        )
        win = WindowInfo(hwnd=0, title="Mock", left=0, top=0, width=1920, height=1080)
        ctx = TaskContext(
            profile=profile,
            hal=create_hal(OperationMode.MOCK, win),
            vision=VisionEngine(PROJECT_ROOT / "assets" / "templates"),
            stop_event=threading.Event(),
            pause_event=threading.Event(),
            log=lambda _lvl, _msg: None,
            tick_interval_sec=0.0,
        )
        registry = build_default_registry()
        registry.register(_CompletedTask)

        runner = PlanRunner(task_factory=registry.create, max_loops=3)
        records = runner.run_plan(ctx)
        self.assertEqual(len(records), 3)

    def test_watchdog_death_and_popup_breakers(self) -> None:
        profile = ProfileConfig(operation_mode=OperationMode.MOCK)
        profile.global_settings.death_max_count = 2
        profile.global_settings.death_wait_seconds = 1
        profile.global_settings.popup_circuit_breaker_limit = 3
        win = WindowInfo(hwnd=0, title="Mock", left=0, top=0, width=1920, height=1080)
        ctx = TaskContext(
            profile=profile,
            hal=create_hal(OperationMode.MOCK, win),
            vision=VisionEngine(PROJECT_ROOT / "assets" / "templates"),
            stop_event=threading.Event(),
            pause_event=threading.Event(),
            log=lambda _lvl, _msg: None,
        )
        guard = GlobalWatchdog(popup_window_sec=10.0)
        self.assertIsNone(guard.record_death(ctx, skip_wait=True))
        res_death = guard.record_death(ctx, skip_wait=True)
        self.assertIsNotNone(res_death)
        assert res_death is not None
        self.assertEqual(res_death.error_code, "ERR_DEATH_LIMIT_REACHED")

        self.assertIsNone(guard.record_popup_close(ctx))
        self.assertIsNone(guard.record_popup_close(ctx))
        res_popup = guard.record_popup_close(ctx)
        self.assertIsNotNone(res_popup)
        assert res_popup is not None
        self.assertEqual(res_popup.error_code, "ERR_POPUP_CIRCUIT_BREAKER")


if __name__ == "__main__":
    unittest.main()
