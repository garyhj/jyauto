"""Always-on-top, click-through translucent status overlay for in-game monitoring."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget


class StatusOverlay(QWidget):
    """Minimal translucent HUD showing current task, state, and F6/F7 hotkeys without stealing clicks."""

    def __init__(self, hotkey_hint: str = "F6 启动 | F7 停止 | F8 暂停") -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._card = QWidget()
        self._card.setStyleSheet(
            "QWidget {"
            "  background-color: rgba(18, 22, 30, 195);"
            "  border: 1px solid rgba(90, 165, 255, 160);"
            "  border-radius: 8px;"
            "}"
            "QLabel { color: #EAF2FF; background: transparent; border: none; }"
        )
        card_layout = QVBoxLayout(self._card)
        card_layout.setContentsMargins(12, 8, 12, 8)
        card_layout.setSpacing(3)

        self.title_label = QLabel("● jyauto 空闲")
        self.title_label.setStyleSheet("font-weight: bold; font-size: 13px; color: #7CC4FF;")
        self.detail_label = QLabel("等待启动计划")
        self.detail_label.setStyleSheet("font-size: 12px; color: #DCE6F5;")
        self.hint_label = QLabel(hotkey_hint)
        self.hint_label.setStyleSheet("font-size: 11px; color: #9AA8BD;")

        card_layout.addWidget(self.title_label)
        card_layout.addWidget(self.detail_label)
        card_layout.addWidget(self.hint_label)
        layout.addWidget(self._card)

        self.move(24, 24)
        self.adjustSize()

    def update_status(self, running: bool, step_text: str, detail_text: str = "") -> None:
        if running:
            self.title_label.setText(f"● 运行中: {step_text}")
            self.title_label.setStyleSheet("font-weight: bold; font-size: 13px; color: #4ADE80;")
        else:
            self.title_label.setText(f"● 空闲: {step_text}")
            self.title_label.setStyleSheet("font-weight: bold; font-size: 13px; color: #7CC4FF;")
        if detail_text:
            self.detail_label.setText(detail_text[:64])
        self.adjustSize()
