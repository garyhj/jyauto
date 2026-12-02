"""Qt QThread worker running PlanRunner without blocking the PySide6 UI thread."""

from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from jyauto.config.models import PlanStep, ProfileConfig
from jyauto.core.fsm.base import TaskContext
from jyauto.core.hal.base import WindowInfo
from jyauto.core.hal.factory import create_hal
from jyauto.core.scheduler.pipeline import PlanRunner
from jyauto.core.vision.matcher import VisionEngine
from jyauto.core.vision.roi import ROIRegistry
from jyauto.tasks import build_default_registry


class PlanWorker(QThread):
    """Background execution thread bridging PlanRunner callbacks to Qt signals."""

    log_signal = Signal(str, str)          # (level, message)
    state_signal = Signal(str, str)        # (task_id, state_name)
    step_signal = Signal(int, int, str)    # (current_idx, total, step_name)
    finished_signal = Signal(int)          # number of executed steps

    def __init__(
        self,
        profile: ProfileConfig,
        window: WindowInfo,
        project_root: Path,
        steps_override: list[PlanStep] | None = None,
    ) -> None:
        super().__init__()
        self.profile = profile
        self.window = window
        self.project_root = project_root
        self.steps_override = steps_override
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()

    def request_stop(self) -> None:
        self.stop_event.set()
        self.pause_event.clear()

    def toggle_pause(self) -> bool:
        if self.pause_event.is_set():
            self.pause_event.clear()
            return False
        self.pause_event.set()
        return True

    def run(self) -> None:
        roi_path = self.project_root / "assets" / "roi" / "default_roi.json"
        roi_registry = ROIRegistry.load(roi_path) if roi_path.exists() else ROIRegistry()
        tpl_dir = (
            Path(self.profile.templates_dir)
            if self.profile.templates_dir.strip()
            else self.project_root / "assets" / "templates"
        )
        vision = VisionEngine(
            templates_dir=tpl_dir,
            roi_registry=roi_registry,
        )
        hal = create_hal(self.profile.operation_mode, self.window)
        registry = build_default_registry()
        runner = PlanRunner(task_factory=registry.create)

        ctx = TaskContext(
            profile=self.profile,
            hal=hal,
            vision=vision,
            stop_event=self.stop_event,
            pause_event=self.pause_event,
            log=lambda lvl, msg: self.log_signal.emit(lvl, msg),
            on_state_change=lambda tid, st: self.state_signal.emit(tid, st),
            snapshots_dir=self.project_root / "snapshots",
        )

        records = runner.run_plan(
            ctx,
            steps=self.steps_override,
            on_step_start=lambda cur, tot, st: self.step_signal.emit(cur, tot, st.display_name),
        )
        self.finished_signal.emit(len(records))
