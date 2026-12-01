"""Interactive PySide6 Template & ROI Picker Tool.

Supports:
- Grabbing a live frame from a bound game window (foreground or background mode)
  or loading any local PNG/BMP screenshot;
- Rubber-band rectangle selection with live pixel & normalized [0..1] ROI readout;
- Saving cropped original templates as PNG (Unicode/Chinese path safe);
- Appending/updating ROI entries in assets/roi/default_roi.json;
- Testing template matching (with optional 4-corner transparency mask) directly on the preview frame.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from jyauto.config.models import OperationMode
from jyauto.core.hal.base import WindowInfo
from jyauto.core.hal.factory import create_hal
from jyauto.core.hal.win32_window import list_windows
from jyauto.core.vision.matcher import VisionEngine, imread_unicode, imwrite_unicode


class ImageCanvas(QLabel):
    """Interactive image widget supporting click-drag rectangle selection and match overlay."""

    selection_changed = Signal(int, int, int, int)  # (x1, y1, x2, y2) in image pixels

    def __init__(self) -> None:
        super().__init__()
        self.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self._base_pixmap: QPixmap | None = None
        self._dragging = False
        self._start_pt = QPoint()
        self._end_pt = QPoint()
        self._selection: QRect | None = None
        self._match_rect: QRect | None = None

    def set_bgr_frame(self, frame: Any) -> None:
        if frame is None:
            return
        h, w = frame.shape[:2]
        rgb = frame[:, :, ::-1].copy()
        qimg = QImage(rgb.data, w, h, w * 3, QImage.Format.Format_RGB888)
        self._base_pixmap = QPixmap.fromImage(qimg)
        self._selection = None
        self._match_rect = None
        self.setFixedSize(w, h)
        self._redraw()

    def set_match_bbox(self, bbox: tuple[int, int, int, int] | None) -> None:
        if bbox is None:
            self._match_rect = None
        else:
            x1, y1, x2, y2 = bbox
            self._match_rect = QRect(x1, y1, max(1, x2 - x1), max(1, y2 - y1))
        self._redraw()

    @property
    def selection_bbox(self) -> tuple[int, int, int, int] | None:
        if self._selection is None or self._selection.isEmpty():
            return None
        r = self._selection.normalized()
        return (r.left(), r.top(), r.right() + 1, r.bottom() + 1)

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._base_pixmap is not None:
            self._dragging = True
            self._start_pt = event.position().toPoint()
            self._end_pt = self._start_pt
            self._selection = QRect(self._start_pt, self._end_pt)
            self._redraw()

    def mouseMoveEvent(self, event: Any) -> None:
        if self._dragging and self._base_pixmap is not None:
            self._end_pt = event.position().toPoint()
            self._selection = QRect(self._start_pt, self._end_pt).normalized()
            self._redraw()

    def mouseReleaseEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self._end_pt = event.position().toPoint()
            self._selection = QRect(self._start_pt, self._end_pt).normalized()
            self._redraw()
            bbox = self.selection_bbox
            if bbox is not None:
                self.selection_changed.emit(*bbox)

    def _redraw(self) -> None:
        if self._base_pixmap is None:
            return
        canvas = self._base_pixmap.copy()
        painter = QPainter(canvas)
        if self._selection is not None and not self._selection.isEmpty():
            painter.setPen(QPen(QColor(255, 64, 64), 2))
            painter.drawRect(self._selection)
        if self._match_rect is not None and not self._match_rect.isEmpty():
            painter.setPen(QPen(QColor(0, 220, 90), 2))
            painter.drawRect(self._match_rect)
        painter.end()
        self.setPixmap(canvas)


class AssetPickerWindow(QMainWindow):
    """Standalone or embedded PySide6 window for capturing templates, ROIs, and testing matches."""

    def __init__(self, project_root: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project_root = project_root
        self.current_frame: Any = None
        self.setWindowTitle("jyauto — 模板与 ROI 框选采集工具")
        self.resize(1200, 800)

        self._build_ui()
        self._refresh_windows()

    def _build_ui(self) -> None:
        central = QWidget()
        layout = QVBoxLayout(central)

        # Row 1: Window capture / Open file
        row1 = QHBoxLayout()
        row1.addWidget(QLabel("窗口:"))
        self.win_combo = QComboBox()
        self.win_combo.setMinimumWidth(240)
        row1.addWidget(self.win_combo)

        btn_refresh = QPushButton("刷新")
        btn_refresh.clicked.connect(self._refresh_windows)
        row1.addWidget(btn_refresh)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("前台截屏", OperationMode.FOREGROUND)
        self.mode_combo.addItem("后台截屏", OperationMode.BACKGROUND)
        row1.addWidget(self.mode_combo)

        btn_grab = QPushButton("抓取窗口画面")
        btn_grab.clicked.connect(self._grab_window)
        row1.addWidget(btn_grab)

        btn_open = QPushButton("打开本地截图...")
        btn_open.clicked.connect(self._open_image)
        row1.addWidget(btn_open)
        row1.addStretch()
        layout.addLayout(row1)

        # Row 2: Save Template / Save ROI / Test Match
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("分组:"))
        self.group_input = QLineEdit("common")
        self.group_input.setMaximumWidth(110)
        row2.addWidget(self.group_input)

        row2.addWidget(QLabel("名称:"))
        self.name_input = QLineEdit("sample")
        self.name_input.setMaximumWidth(150)
        row2.addWidget(self.name_input)

        btn_save_tpl = QPushButton("保存选区为模板 PNG")
        btn_save_tpl.clicked.connect(self._save_template)
        row2.addWidget(btn_save_tpl)

        btn_save_roi = QPushButton("写入 ROI 配置")
        btn_save_roi.clicked.connect(self._save_roi)
        row2.addWidget(btn_save_roi)

        row2.addSpacing(12)
        self.chk_corner_mask = QCheckBox("四角透明掩码")
        self.chk_corner_mask.setChecked(True)
        row2.addWidget(self.chk_corner_mask)

        self.spin_thresh = QDoubleSpinBox()
        self.spin_thresh.setRange(0.1, 0.99)
        self.spin_thresh.setSingleStep(0.05)
        self.spin_thresh.setValue(0.85)
        row2.addWidget(QLabel("阈值:"))
        row2.addWidget(self.spin_thresh)

        btn_test = QPushButton("测试模板匹配...")
        btn_test.clicked.connect(self._test_match)
        row2.addWidget(btn_test)
        row2.addStretch()
        layout.addLayout(row2)

        # Status readout
        self.info_label = QLabel("提示：先抓取游戏画面或打开本地截图，然后按住鼠标左键拖拽框选区域。")
        layout.addWidget(self.info_label)

        # Scrollable canvas
        self.canvas = ImageCanvas()
        self.canvas.selection_changed.connect(self._on_selection_changed)
        scroll = QScrollArea()
        scroll.setWidget(self.canvas)
        scroll.setWidgetResizable(False)
        layout.addWidget(scroll, stretch=1)

        self.setCentralWidget(central)

    def _refresh_windows(self) -> None:
        self.win_combo.clear()
        for w in list_windows(""):
            self.win_combo.addItem(f"{w.title} ({w.width}x{w.height})", w)

    def _grab_window(self) -> None:
        win = self.win_combo.currentData()
        if not isinstance(win, WindowInfo):
            QMessageBox.warning(self, "提示", "未检测到可抓取的窗口，请先打开本地截图或刷新窗口列表。")
            return
        mode = self.mode_combo.currentData()
        hal = create_hal(mode, win)
        try:
            frame = hal.capture.grab(win)
        except Exception as exc:
            QMessageBox.critical(self, "截屏失败", str(exc))
            return
        if frame is None:
            QMessageBox.warning(self, "提示", "截屏返回空画面（后台模式请确认窗口未最小化）。")
            return
        self.current_frame = frame
        self.canvas.set_bgr_frame(frame)
        self.info_label.setText(f"已抓取窗口画面: {frame.shape[1]}x{frame.shape[0]}")

    def _open_image(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择截图文件",
            str(self.project_root),
            "Images (*.png *.bmp *.jpg *.jpeg)",
        )
        if not file_path:
            return
        frame = imread_unicode(file_path)
        if frame is None:
            QMessageBox.critical(self, "读取失败", f"无法读取图片: {file_path}")
            return
        self.current_frame = frame
        self.canvas.set_bgr_frame(frame)
        self.info_label.setText(f"已加载图片: {Path(file_path).name} ({frame.shape[1]}x{frame.shape[0]})")

    def _on_selection_changed(self, x1: int, y1: int, x2: int, y2: int) -> None:
        if self.current_frame is None:
            return
        h, w = self.current_frame.shape[:2]
        rx1, ry1, rx2, ry2 = round(x1 / w, 4), round(y1 / h, 4), round(x2 / w, 4), round(y2 / h, 4)
        self.info_label.setText(
            f"选区像素: ({x1}, {y1}) -> ({x2}, {y2}) [宽 {x2 - x1} × 高 {y2 - y1}]  |  "
            f"归一化 ROI: [{rx1}, {ry1}, {rx2}, {ry2}]"
        )

    def _save_template(self) -> None:
        if self.current_frame is None or self.canvas.selection_bbox is None:
            QMessageBox.warning(self, "提示", "请先加载画面并框选目标区域。")
            return
        x1, y1, x2, y2 = self.canvas.selection_bbox
        crop = self.current_frame[y1:y2, x1:x2]
        if crop.size == 0:
            return
        group = self.group_input.text().strip() or "common"
        name = self.name_input.text().strip() or "sample"
        out_path = self.project_root / "assets" / "templates" / group / f"{name}.png"
        if imwrite_unicode(out_path, crop):
            self.info_label.setText(f"模板已保存: {out_path}")
        else:
            QMessageBox.critical(self, "保存失败", f"无法写入模板文件: {out_path}")

    def _save_roi(self) -> None:
        if self.current_frame is None or self.canvas.selection_bbox is None:
            QMessageBox.warning(self, "提示", "请先加载画面并框选 ROI 区域。")
            return
        h, w = self.current_frame.shape[:2]
        x1, y1, x2, y2 = self.canvas.selection_bbox
        roi_name = self.name_input.text().strip() or "custom_roi"
        roi_path = self.project_root / "assets" / "roi" / "default_roi.json"
        data = (
            json.loads(roi_path.read_text(encoding="utf-8"))
            if roi_path.exists()
            else {"base_resolution": [w, h], "regions": {}}
        )
        data.setdefault("regions", {})[roi_name] = [
            round(x1 / w, 4),
            round(y1 / h, 4),
            round(x2 / w, 4),
            round(y2 / h, 4),
        ]
        roi_path.parent.mkdir(parents=True, exist_ok=True)
        roi_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        self.info_label.setText(f"ROI '{roi_name}' 已写入: {roi_path}")

    def _test_match(self) -> None:
        if self.current_frame is None:
            QMessageBox.warning(self, "提示", "请先加载待检测画面。")
            return
        tpl_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择要测试的模板图片 (PNG/BMP)",
            str(self.project_root / "assets" / "templates"),
            "Images (*.png *.bmp *.jpg)",
        )
        if not tpl_path:
            return
        tpl_file = Path(tpl_path)
        engine = VisionEngine(templates_dir=tpl_file.parent)
        res = engine.find_any_template(
            self.current_frame,
            [tpl_file.name],
            roi_name="full_screen",
            threshold=float(self.spin_thresh.value()),
            use_corner_mask=self.chk_corner_mask.isChecked(),
        )
        if res is None:
            self.canvas.set_match_bbox(None)
            self.info_label.setText(f"未命中模板: {tpl_file.name} (阈值 >= {self.spin_thresh.value():.2f})")
        else:
            self.canvas.set_match_bbox(res.bbox)
            self.info_label.setText(
                f"命中模板 {tpl_file.name}! 得分: {res.score:.4f}, 中心: ({res.center_x}, {res.center_y}), 框: {res.bbox}"
            )


def main() -> int:
    app = QApplication(sys.argv)
    project_root = Path(__file__).resolve().parents[3]
    win = AssetPickerWindow(project_root=project_root)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
