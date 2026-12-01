"""Pro-grade PySide6 Template & ROI Picker Tool (foundation for accurate visual recognition).

Features:
- Live foreground/background window capture + 3-second delayed capture (for foreground games);
- Open local PNG/BMP screenshots for offline picking & testing;
- Pixel-crisp Zoom (100% / 200% / 300% / 400%) for accurate small-icon boxing;
- Visual overlay of all saved ROIs from assets/roi/default_roi.json;
- Right-side inspector showing zoomed crop preview & live 4-corner transparency mask preview;
- Quick standard naming presets for QTE 7-keys, EnvInit anchors, and ROIs;
- Single-template match test AND full QTE 7-key sequence visual test (green boxes + labels).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from jyauto.config.models import OperationMode
from jyauto.core.hal.base import WindowInfo
from jyauto.core.hal.factory import create_hal
from jyauto.core.hal.win32_window import list_windows
from jyauto.core.qte.solver import KEY_SYMBOLS, QTE_TEMPLATE_PRESETS, QTEConfig, QTESolver
from jyauto.core.vision.matcher import (
    VisionEngine,
    build_corner_transparency_mask,
    imread_unicode,
    imwrite_unicode,
)
from jyauto.core.vision.roi import ROIRegistry

TEMPLATE_PRESETS: list[tuple[str, str, str]] = [
    ("QTE - 上 (↑)", "dailies", "qte_up"),
    ("QTE - 下 (↓)", "dailies", "qte_down"),
    ("QTE - 左 (←)", "dailies", "qte_left"),
    ("QTE - 右 (→)", "dailies", "qte_right"),
    ("QTE - J 键", "dailies", "qte_j"),
    ("QTE - K 键", "dailies", "qte_k"),
    ("QTE - L 键", "dailies", "qte_l"),
    ("初始环境 - 头像锚点", "env_init", "avatar"),
    ("初始环境 - 小地图锚点", "env_init", "minimap"),
    ("通用 - 弹窗右上红叉", "common", "popup_close"),
    ("通用 - 死亡就近疗伤", "common", "revive_nearby"),
]

ROI_PRESETS: list[str] = [
    "qte_bar",
    "minimap_area",
    "minimap_coords",
    "avatar_area",
    "quest_tracker",
    "target_hp_bar",
    "popup_close_area",
    "bottom_skill_bar",
]


def _bgr_to_pixmap(frame: Any) -> QPixmap:
    h, w = frame.shape[:2]
    rgb = frame[:, :, ::-1].copy()
    qimg = QImage(rgb.data, w, h, w * 3, QImage.Format.Format_RGB888)
    return QPixmap.fromImage(qimg)


def _gray_to_pixmap(gray: Any) -> QPixmap:
    h, w = gray.shape[:2]
    buf = gray.copy()
    qimg = QImage(buf.data, w, h, w, QImage.Format.Format_Grayscale8)
    return QPixmap.fromImage(qimg)


class ImageCanvas(QLabel):
    """Zoomable image canvas with rubber-band selection, saved-ROI overlay, and labeled match boxes."""

    selection_changed = Signal(int, int, int, int)  # (x1, y1, x2, y2) in original image pixels

    def __init__(self) -> None:
        super().__init__()
        self.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self._base_pixmap: QPixmap | None = None
        self._zoom: float = 1.0
        self._dragging = False
        self._start_px = QPoint()
        self._end_px = QPoint()
        self._selection_px: QRect | None = None
        self._match_boxes: list[tuple[tuple[int, int, int, int], str]] = []
        self._roi_boxes: list[tuple[tuple[int, int, int, int], str]] = []
        self._show_rois = True

    def set_bgr_frame(self, frame: Any) -> None:
        if frame is None:
            return
        self._base_pixmap = _bgr_to_pixmap(frame)
        self._selection_px = None
        self._match_boxes = []
        self._apply_zoom_size()
        self._redraw()

    def set_zoom(self, zoom: float) -> None:
        self._zoom = max(0.5, min(6.0, zoom))
        self._apply_zoom_size()
        self._redraw()

    def set_roi_overlays(self, boxes: list[tuple[tuple[int, int, int, int], str]], visible: bool) -> None:
        self._roi_boxes = boxes
        self._show_rois = visible
        self._redraw()

    def set_match_overlays(self, boxes: list[tuple[tuple[int, int, int, int], str]]) -> None:
        self._match_boxes = boxes
        self._redraw()

    @property
    def selection_bbox(self) -> tuple[int, int, int, int] | None:
        if self._selection_px is None or self._selection_px.isEmpty() or self._base_pixmap is None:
            return None
        r = self._selection_px.normalized()
        w, h = self._base_pixmap.width(), self._base_pixmap.height()
        x1 = max(0, min(w - 1, r.left()))
        y1 = max(0, min(h - 1, r.top()))
        x2 = max(x1 + 1, min(w, r.right() + 1))
        y2 = max(y1 + 1, min(h, r.bottom() + 1))
        return (x1, y1, x2, y2)

    def _to_image_pt(self, widget_pt: QPoint) -> QPoint:
        if self._base_pixmap is None:
            return QPoint(0, 0)
        ix = int(widget_pt.x() / self._zoom)
        iy = int(widget_pt.y() / self._zoom)
        ix = max(0, min(self._base_pixmap.width() - 1, ix))
        iy = max(0, min(self._base_pixmap.height() - 1, iy))
        return QPoint(ix, iy)

    def _apply_zoom_size(self) -> None:
        if self._base_pixmap is None:
            return
        w = max(1, int(round(self._base_pixmap.width() * self._zoom)))
        h = max(1, int(round(self._base_pixmap.height() * self._zoom)))
        self.setFixedSize(w, h)

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._base_pixmap is not None:
            self._dragging = True
            self._start_px = self._to_image_pt(event.position().toPoint())
            self._end_px = self._start_px
            self._selection_px = QRect(self._start_px, self._end_px)
            self._redraw()

    def mouseMoveEvent(self, event: Any) -> None:
        if self._dragging and self._base_pixmap is not None:
            self._end_px = self._to_image_pt(event.position().toPoint())
            self._selection_px = QRect(self._start_px, self._end_px).normalized()
            self._redraw()

    def mouseReleaseEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self._end_px = self._to_image_pt(event.position().toPoint())
            self._selection_px = QRect(self._start_px, self._end_px).normalized()
            self._redraw()
            bbox = self.selection_bbox
            if bbox is not None:
                self.selection_changed.emit(*bbox)

    def _scale_rect(self, x1: int, y1: int, x2: int, y2: int) -> QRect:
        sx1 = int(round(x1 * self._zoom))
        sy1 = int(round(y1 * self._zoom))
        sx2 = int(round(x2 * self._zoom))
        sy2 = int(round(y2 * self._zoom))
        return QRect(sx1, sy1, max(1, sx2 - sx1), max(1, sy2 - sy1))

    def _redraw(self) -> None:
        if self._base_pixmap is None:
            return
        target_w = max(1, int(round(self._base_pixmap.width() * self._zoom)))
        target_h = max(1, int(round(self._base_pixmap.height() * self._zoom)))
        scaled = self._base_pixmap.scaled(
            target_w,
            target_h,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )

        painter = QPainter(scaled)
        font = QFont()
        font.setPointSize(9)
        font.setBold(True)
        painter.setFont(font)

        if self._show_rois:
            roi_pen = QPen(QColor(80, 170, 255, 210), 1, Qt.PenStyle.DashLine)
            for (x1, y1, x2, y2), label in self._roi_boxes:
                painter.setPen(roi_pen)
                r = self._scale_rect(x1, y1, x2, y2)
                painter.drawRect(r)
                painter.drawText(r.left() + 3, max(12, r.top() + 12), label)

        if self._selection_px is not None and not self._selection_px.isEmpty():
            bbox = self.selection_bbox
            if bbox is not None:
                painter.setPen(QPen(QColor(255, 68, 68), 2))
                painter.drawRect(self._scale_rect(*bbox))

        if self._match_boxes:
            match_pen = QPen(QColor(34, 220, 100), 2)
            for (x1, y1, x2, y2), label in self._match_boxes:
                painter.setPen(match_pen)
                r = self._scale_rect(x1, y1, x2, y2)
                painter.drawRect(r)
                if label:
                    painter.drawText(r.left() + 2, max(12, r.top() - 3), label)

        painter.end()
        self.setPixmap(scaled)


class AssetPickerWindow(QMainWindow):
    """Polished PySide6 window for capturing original templates, managing ROIs, and verifying recognition."""

    def __init__(
        self,
        project_root: Path,
        templates_dir_override: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.project_root = project_root
        self.templates_dir_override = templates_dir_override.strip()
        self.current_frame: Any = None
        self._delay_remaining = 0
        self._delay_timer = QTimer(self)
        self._delay_timer.timeout.connect(self._on_delay_tick)

        self.setWindowTitle("jyauto — 模板与 ROI 精采调试工具")
        self.resize(1320, 840)

        self._build_ui()
        self._refresh_windows()

    def _effective_templates_dir(self) -> Path:
        if self.templates_dir_override:
            return Path(self.templates_dir_override)
        return self.project_root / "assets" / "templates"

    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # --- Top Capture & Zoom Bar ---
        bar = QHBoxLayout()
        bar.addWidget(QLabel("窗口:"))
        self.win_combo = QComboBox()
        self.win_combo.setMinimumWidth(220)
        bar.addWidget(self.win_combo)

        btn_refresh = QPushButton("刷新")
        btn_refresh.clicked.connect(self._refresh_windows)
        bar.addWidget(btn_refresh)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("前台截屏", OperationMode.FOREGROUND)
        self.mode_combo.addItem("后台截屏", OperationMode.BACKGROUND)
        bar.addWidget(self.mode_combo)

        btn_grab = QPushButton("立即抓屏")
        btn_grab.clicked.connect(self._grab_window)
        bar.addWidget(btn_grab)

        self.btn_delay_grab = QPushButton("延迟 3 秒抓屏")
        self.btn_delay_grab.clicked.connect(self._start_delayed_grab)
        bar.addWidget(self.btn_delay_grab)

        btn_open = QPushButton("打开本地截图...")
        btn_open.clicked.connect(self._open_image)
        bar.addWidget(btn_open)

        bar.addSpacing(12)
        bar.addWidget(QLabel("缩放:"))
        self.zoom_combo = QComboBox()
        for label, val in (("100%", 1.0), ("200%", 2.0), ("300%", 3.0), ("400%", 4.0)):
            self.zoom_combo.addItem(label, val)
        self.zoom_combo.currentIndexChanged.connect(
            lambda: self.canvas.set_zoom(float(self.zoom_combo.currentData()))
        )
        bar.addWidget(self.zoom_combo)

        self.chk_show_rois = QCheckBox("显示已保存 ROI")
        self.chk_show_rois.setChecked(True)
        self.chk_show_rois.toggled.connect(self._refresh_roi_overlay)
        bar.addWidget(self.chk_show_rois)

        bar.addStretch()
        root.addLayout(bar)

        # --- Main Splitter: Left Canvas + Right Inspector ---
        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.canvas = ImageCanvas()
        self.canvas.selection_changed.connect(self._on_selection_changed)
        scroll = QScrollArea()
        scroll.setWidget(self.canvas)
        scroll.setWidgetResizable(False)
        splitter.addWidget(scroll)

        inspector = self._build_inspector()
        inspector.setMinimumWidth(330)
        inspector.setMaximumWidth(400)
        splitter.addWidget(inspector)
        splitter.setSizes([960, 340])

        root.addWidget(splitter, stretch=1)

        self.status_label = QLabel(
            "提示：先用「延迟 3 秒抓屏」或「打开本地截图」加载游戏画面，调到 200%~400% 缩放后拖拽框选图标。"
        )
        root.addWidget(self.status_label)
        self.setCentralWidget(central)

    def _build_inspector(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 0, 0, 0)
        layout.setSpacing(10)

        # 1. Selection & Mask Preview
        preview_box = QGroupBox("选区放大预览 & 四角掩码")
        p_layout = QVBoxLayout(preview_box)
        self.crop_info_label = QLabel("尚未框选区域")
        self.crop_info_label.setWordWrap(True)
        p_layout.addWidget(self.crop_info_label)

        img_row = QHBoxLayout()
        self.crop_preview = QLabel("原图选区")
        self.crop_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.crop_preview.setFixedSize(136, 100)
        self.crop_preview.setStyleSheet("border: 1px solid #555; background: #1E1E1E;")
        img_row.addWidget(self.crop_preview)

        self.mask_preview = QLabel("四角掩码")
        self.mask_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mask_preview.setFixedSize(136, 100)
        self.mask_preview.setStyleSheet("border: 1px solid #555; background: #1E1E1E;")
        img_row.addWidget(self.mask_preview)
        p_layout.addLayout(img_row)
        layout.addWidget(preview_box)

        # 2. Save Template
        tpl_box = QGroupBox("保存为原创模板 (PNG)")
        tpl_form = QFormLayout(tpl_box)
        self.preset_tpl_combo = QComboBox()
        self.preset_tpl_combo.addItem("-- 快捷选择标准模板 --", None)
        for label, grp, name in TEMPLATE_PRESETS:
            self.preset_tpl_combo.addItem(f"{label} ({grp}/{name}.png)", (grp, name))
        self.preset_tpl_combo.currentIndexChanged.connect(self._apply_tpl_preset)
        tpl_form.addRow("快捷预设:", self.preset_tpl_combo)

        self.group_input = QLineEdit("dailies")
        tpl_form.addRow("分组目录:", self.group_input)
        self.name_input = QLineEdit("qte_up")
        tpl_form.addRow("模板名称:", self.name_input)

        btn_save_tpl = QPushButton("💾 保存选区为模板 PNG")
        btn_save_tpl.clicked.connect(self._save_template)
        tpl_form.addRow("", btn_save_tpl)
        layout.addWidget(tpl_box)

        # 3. Save ROI
        roi_box = QGroupBox("保存为归一化 ROI 区域")
        roi_form = QFormLayout(roi_box)
        self.roi_name_combo = QComboBox()
        self.roi_name_combo.setEditable(True)
        self.roi_name_combo.addItems(ROI_PRESETS)
        roi_form.addRow("ROI 名称:", self.roi_name_combo)

        btn_save_roi = QPushButton("📐 写入 assets/roi/default_roi.json")
        btn_save_roi.clicked.connect(self._save_roi)
        roi_form.addRow("", btn_save_roi)
        layout.addWidget(roi_box)

        # 4. Recognition Verification
        test_box = QGroupBox("离线识别准确率测试")
        test_form = QFormLayout(test_box)
        self.test_preset_combo = QComboBox()
        self.test_preset_combo.addItem("原创 PNG (dailies/qte_*.png)", "default")
        self.test_preset_combo.addItem("兼容 BMP (团练-*.bmp)", "legacy_bmp")
        test_form.addRow("QTE 预设:", self.test_preset_combo)

        self.chk_corner_mask = QCheckBox("启用四角透明掩码")
        self.chk_corner_mask.setChecked(True)
        test_form.addRow("", self.chk_corner_mask)

        self.spin_thresh = QDoubleSpinBox()
        self.spin_thresh.setRange(0.50, 0.99)
        self.spin_thresh.setSingleStep(0.02)
        self.spin_thresh.setValue(0.85)
        test_form.addRow("匹配阈值:", self.spin_thresh)

        btn_test_qte = QPushButton("🎯 测试 QTE 全序列识别")
        btn_test_qte.clicked.connect(self._test_qte_sequence)
        test_form.addRow("", btn_test_qte)

        btn_test_single = QPushButton("🔍 测试单个模板文件...")
        btn_test_single.clicked.connect(self._test_single_match)
        test_form.addRow("", btn_test_single)

        self.test_result_label = QLabel("尚未测试")
        self.test_result_label.setWordWrap(True)
        test_form.addRow("结果:", self.test_result_label)
        layout.addWidget(test_box)

        layout.addStretch()
        return panel

    def _apply_tpl_preset(self) -> None:
        data = self.preset_tpl_combo.currentData()
        if data is not None:
            grp, name = data
            self.group_input.setText(grp)
            self.name_input.setText(name)

    def _refresh_windows(self) -> None:
        self.win_combo.clear()
        for w in list_windows(""):
            self.win_combo.addItem(f"{w.title} ({w.width}x{w.height})", w)

    def _start_delayed_grab(self) -> None:
        self._delay_remaining = 3
        self.btn_delay_grab.setEnabled(False)
        self.btn_delay_grab.setText("3 秒后抓屏...")
        self.status_label.setText("请立即切到游戏窗口并保持目标画面显示，3 秒后自动抓屏...")
        self._delay_timer.start(1000)

    def _on_delay_tick(self) -> None:
        self._delay_remaining -= 1
        if self._delay_remaining > 0:
            self.btn_delay_grab.setText(f"{self._delay_remaining} 秒后抓屏...")
            return
        self._delay_timer.stop()
        self.btn_delay_grab.setEnabled(True)
        self.btn_delay_grab.setText("延迟 3 秒抓屏")
        self._grab_window()

    def _grab_window(self) -> None:
        win = self.win_combo.currentData()
        if not isinstance(win, WindowInfo):
            QMessageBox.warning(self, "提示", "未检测到可抓取的窗口，请先刷新窗口列表或打开本地截图。")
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
        self._refresh_roi_overlay()
        self.status_label.setText(f"已抓取窗口画面: {frame.shape[1]}x{frame.shape[0]}")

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
        self._refresh_roi_overlay()
        self.status_label.setText(f"已加载图片: {Path(file_path).name} ({frame.shape[1]}x{frame.shape[0]})")

    def _refresh_roi_overlay(self) -> None:
        if self.current_frame is None:
            return
        h, w = self.current_frame.shape[:2]
        roi_path = self.project_root / "assets" / "roi" / "default_roi.json"
        boxes: list[tuple[tuple[int, int, int, int], str]] = []
        if roi_path.exists():
            try:
                raw = json.loads(roi_path.read_text(encoding="utf-8"))
                reg = ROIRegistry.load(roi_path)
                for name in raw.get("regions", {}):
                    if name == "full_screen":
                        continue
                    r = reg.resolve(name, w, h)
                    boxes.append(((r.x1, r.y1, r.x2, r.y2), name))
            except Exception:
                pass
        self.canvas.set_roi_overlays(boxes, self.chk_show_rois.isChecked())

    def _on_selection_changed(self, x1: int, y1: int, x2: int, y2: int) -> None:
        if self.current_frame is None:
            return
        h, w = self.current_frame.shape[:2]
        crop = self.current_frame[y1:y2, x1:x2]
        if crop.size == 0:
            return

        rx1, ry1, rx2, ry2 = round(x1 / w, 4), round(y1 / h, 4), round(x2 / w, 4), round(y2 / h, 4)
        self.crop_info_label.setText(
            f"像素: ({x1},{y1})→({x2},{y2}) | {x2 - x1}×{y2 - y1}\n"
            f"ROI: [{rx1}, {ry1}, {rx2}, {ry2}]"
        )

        pix = _bgr_to_pixmap(crop).scaled(
            self.crop_preview.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
        self.crop_preview.setPixmap(pix)

        mask = build_corner_transparency_mask(crop)
        if mask is not None:
            mpix = _gray_to_pixmap(mask).scaled(
                self.mask_preview.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.FastTransformation,
            )
            self.mask_preview.setPixmap(mpix)
        else:
            self.mask_preview.clear()
            self.mask_preview.setText("无统一四角背景\n(使用全图匹配)")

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
            self.status_label.setText(f"模板已保存: {out_path}")
        else:
            QMessageBox.critical(self, "保存失败", f"无法写入模板文件: {out_path}")

    def _save_roi(self) -> None:
        if self.current_frame is None or self.canvas.selection_bbox is None:
            QMessageBox.warning(self, "提示", "请先加载画面并框选 ROI 区域。")
            return
        h, w = self.current_frame.shape[:2]
        x1, y1, x2, y2 = self.canvas.selection_bbox
        roi_name = self.roi_name_combo.currentText().strip() or "custom_roi"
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
        self._refresh_roi_overlay()
        self.status_label.setText(f"ROI '{roi_name}' 已写入并刷新叠加框: {roi_path}")

    def _test_single_match(self) -> None:
        if self.current_frame is None:
            QMessageBox.warning(self, "提示", "请先加载待检测画面。")
            return
        tpl_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择要测试的模板图片 (PNG/BMP)",
            str(self._effective_templates_dir()),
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
            self.canvas.set_match_overlays([])
            self.test_result_label.setText(f"未命中: {tpl_file.name} (阈值 >= {self.spin_thresh.value():.2f})")
        else:
            self.canvas.set_match_overlays([(res.bbox, f"{tpl_file.stem} ({res.score:.2f})")])
            self.test_result_label.setText(
                f"命中 {tpl_file.name}! 得分 {res.score:.4f}, 中心 ({res.center_x}, {res.center_y})"
            )

    def _test_qte_sequence(self) -> None:
        if self.current_frame is None:
            QMessageBox.warning(self, "提示", "请先加载包含 QTE 按键条的画面。")
            return
        roi_path = self.project_root / "assets" / "roi" / "default_roi.json"
        roi_reg = ROIRegistry.load(roi_path) if roi_path.exists() else ROIRegistry()
        tpl_dir = self._effective_templates_dir()
        engine = VisionEngine(templates_dir=tpl_dir, roi_registry=roi_reg)

        preset_name = str(self.test_preset_combo.currentData())
        pairs = QTE_TEMPLATE_PRESETS.get(preset_name, QTE_TEMPLATE_PRESETS["default"])
        templates = [tpl for tpl, _ in pairs]
        matches = engine.find_all_templates(
            self.current_frame,
            templates,
            roi_name="qte_bar",
            threshold=float(self.spin_thresh.value()),
            use_corner_mask=self.chk_corner_mask.isChecked(),
        )
        solver = QTESolver(QTEConfig(template_preset=preset_name))
        aligned = solver.filter_row_aligned(matches)
        if not aligned:
            self.canvas.set_match_overlays([])
            self.test_result_label.setText(
                f"未识别到 QTE 序列 (目录: {tpl_dir}, 预设: {preset_name}, ROI: qte_bar)"
            )
            return

        overlays = []
        keys = []
        for m in aligned:
            key_name = pairs[m.matched_index][1]
            keys.append(key_name)
            sym = KEY_SYMBOLS.get(key_name, key_name.upper())
            overlays.append((m.bbox, f"{sym} {m.score:.2f}"))

        self.canvas.set_match_overlays(overlays)
        seq_str = solver.format_sequence(keys)
        self.test_result_label.setText(f"识别到 {len(keys)} 键序列: {seq_str}")


def main() -> int:
    app = QApplication(sys.argv)
    project_root = Path(__file__).resolve().parents[3]
    win = AssetPickerWindow(project_root=project_root)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
