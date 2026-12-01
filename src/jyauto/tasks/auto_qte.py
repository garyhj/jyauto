"""Phase 1 Task: 自动按 ↑↓←→JK 键 (High-FPS QTE helper)."""

from __future__ import annotations

from typing import Any

from jyauto.core.fsm.base import BaseTask, TaskContext, TaskResult, TaskStatus

QTE_TEMPLATES: list[tuple[str, str]] = [
    ("dailies/qte_up.png", "up"),
    ("dailies/qte_down.png", "down"),
    ("dailies/qte_left.png", "left"),
    ("dailies/qte_right.png", "right"),
    ("dailies/qte_j.png", "j"),
    ("dailies/qte_k.png", "k"),
    ("dailies/qte_l.png", "l"),
]


class AutoQTETask(BaseTask):
    """Continuously scans the QTE bar ROI and dispatches directional/JKL keystrokes."""

    task_id = "auto_qte"
    display_name = "自动按↑↓←→JK键"
    state_timeout_sec = 3600.0

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        super().__init__(params)
        self.key_count = 0

    def tick(self, ctx: TaskContext, frame: Any) -> TaskResult | None:
        if self.state == "INIT":
            self.transition("SCAN_QTE", ctx, "开始高频监听 QTE 按键条")
            return None

        if frame is None:
            return None

        templates = [tpl for tpl, _ in QTE_TEMPLATES]
        match = ctx.vision.find_any_template(frame, templates, roi_name="qte_bar", threshold=0.86)
        if match is not None:
            _, key_name = QTE_TEMPLATES[match.matched_index]
            ctx.hal.input.press_key(ctx.hal.window, key_name, hold_ms=40)
            self.key_count += 1
            ctx.log("INFO", f"[自动QTE] 识别并按下: {key_name} (累计 {self.key_count})")

        max_keys = int(self.params.get("max_keys", 0) or 0)
        if max_keys > 0 and self.key_count >= max_keys:
            return TaskResult(
                status=TaskStatus.COMPLETED,
                message=f"已完成 {self.key_count} 次 QTE 按键",
                metrics={"key_count": self.key_count},
            )
        return None
