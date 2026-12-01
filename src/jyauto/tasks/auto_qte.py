"""Phase 1 Task: 自动按 ↑↓←→JK 键 (High-FPS QTE sequence helper powered by QTESolver)."""

from __future__ import annotations

from typing import Any

from jyauto.core.fsm.base import BaseTask, TaskContext, TaskResult, TaskStatus
from jyauto.core.qte.solver import QTEConfig, QTESolver


class AutoQTETask(BaseTask):
    """Continuously scans the QTE bar ROI and dispatches confirmed key sequences."""

    task_id = "auto_qte"
    display_name = "自动按↑↓←→JK键"
    state_timeout_sec = 7200.0

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        super().__init__(params)
        cfg = QTEConfig(
            roi_name=str(self.params.get("roi_name", "qte_bar")),
            threshold=float(self.params.get("threshold", 0.85)),
            use_corner_mask=bool(self.params.get("use_corner_mask", True)),
            confirm_frames=int(self.params.get("confirm_frames", 2)),
            cooldown_sec=float(self.params.get("cooldown_sec", 1.5)),
            key_hold_ms=int(self.params.get("key_hold_ms", 40)),
            key_interval_ms=int(self.params.get("key_interval_ms", 65)),
            template_preset=str(self.params.get("template_preset", "default")),
        )
        self.solver = QTESolver(cfg)

    def tick(self, ctx: TaskContext, frame: Any) -> TaskResult | None:
        if self.state == "INIT":
            ctx.tick_interval_sec = float(self.params.get("poll_interval_sec", 0.05))
            self.solver.reset()
            self.transition(
                "SCAN_QTE",
                ctx,
                f"高频监听 QTE (preset={self.solver.config.template_preset}, 阈值={self.solver.config.threshold})",
            )
            return None

        if frame is None:
            return None

        self.solver.step(ctx, frame)

        max_rounds = int(self.params.get("max_rounds", 0) or 0)
        if max_rounds > 0 and self.solver.rounds_completed >= max_rounds:
            return TaskResult(
                status=TaskStatus.COMPLETED,
                message=f"已完成 {self.solver.rounds_completed} 轮 QTE ({self.solver.keys_pressed} 键)",
                metrics={
                    "rounds_completed": self.solver.rounds_completed,
                    "keys_pressed": self.solver.keys_pressed,
                },
            )
        return None
