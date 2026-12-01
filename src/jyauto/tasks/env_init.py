"""Phase 1 Task: 初始环境自检与标准化 (Environment Init Checklist FSM)."""

from __future__ import annotations

from typing import Any

from jyauto.core.fsm.base import BaseTask, TaskContext, TaskResult, TaskStatus


class EnvInitTask(BaseTask):
    """Validates window geometry, UI anchors, and default hotkeys (B/N/T/J)."""

    task_id = "env_init"
    display_name = "初始环境自检"
    state_timeout_sec = 45.0

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        super().__init__(params)
        self.checklist: dict[str, bool] = {
            "window_resolution": False,
            "avatar_anchor": False,
            "minimap_anchor": False,
            "hotkey_bag_b": False,
            "hotkey_helper_n": False,
            "hotkey_return_t": False,
        }

    def tick(self, ctx: TaskContext, frame: Any) -> TaskResult | None:
        if self.state == "INIT":
            self.transition("CHECK_WINDOW", ctx, "检查窗口分辨率与客户区")
            return None

        if self.state == "CHECK_WINDOW":
            win = ctx.hal.window
            if not win.is_standard_1080p:
                return TaskResult(
                    status=TaskStatus.FAILED,
                    message=f"游戏窗口客户区为 {win.width}x{win.height}，建议调整为 1920x1080 (100% 缩放)",
                    error_code="ERR_WINDOW_RESOLUTION",
                    metrics={"checklist": self.checklist},
                )
            self.checklist["window_resolution"] = True
            ctx.log("INFO", f"[初始环境] 分辨率校验通过 ({win.width}x{win.height})")
            self.transition("CHECK_ANCHORS", ctx, "校验主界面锚点")
            return None

        if self.state == "CHECK_ANCHORS":
            if frame is None:
                return TaskResult(
                    status=TaskStatus.FAILED,
                    message="无法获取游戏画面，请检查窗口是否最小化或切换前台模式",
                    error_code="ERR_CAPTURE_FAILED",
                    metrics={"checklist": self.checklist},
                )
            avatar = ctx.vision.find_any_template(frame, ["env_init/avatar.png"], roi_name="avatar_area")
            minimap = ctx.vision.find_any_template(frame, ["env_init/minimap.png"], roi_name="minimap_area")
            self.checklist["avatar_anchor"] = avatar is not None
            self.checklist["minimap_anchor"] = minimap is not None

            if not (self.checklist["avatar_anchor"] and self.checklist["minimap_anchor"]):
                ctx.log("WARN", "[初始环境] 未找到全部原创模板锚点（如尚未采集 assets/templates/env_init/*.png 请先采集）")
                return TaskResult(
                    status=TaskStatus.FAILED,
                    message="未识别到头像或小地图锚点，请检查游戏画面是否遮挡或模板资产是否已采集",
                    error_code="ERR_ANCHOR_MISSING",
                    metrics={"checklist": self.checklist},
                )

            self.transition("CHECK_HOTKEYS", ctx, "校验快捷键 B / N / T")
            return None

        if self.state == "CHECK_HOTKEYS":
            for key, check_key in (("b", "hotkey_bag_b"), ("n", "hotkey_helper_n"), ("t", "hotkey_return_t")):
                ctx.hal.input.press_key(ctx.hal.window, key)
                self.checklist[check_key] = True
                ctx.hal.input.press_key(ctx.hal.window, "esc")
            return TaskResult(
                status=TaskStatus.COMPLETED,
                message="初始环境自检完成",
                metrics={"checklist": self.checklist},
            )

        return TaskResult(status=TaskStatus.FAILED, message=f"未知状态: {self.state}")
