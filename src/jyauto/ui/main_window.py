"""PySide6 MainWindow — feature-first layout with dedicated QTE, Settings/AssetPicker, Logs, and Plan pages."""

from __future__ import annotations

import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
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
    QPlainTextEdit,
    QProgressDialog,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from jyauto import __version__
from jyauto.config.models import OperationMode, PlanStep, ProfileConfig
from jyauto.core.hal.base import WindowInfo
from jyauto.core.hal.win32_admin import is_admin
from jyauto.core.hal.win32_hotkey import Win32GlobalHotkeyManager
from jyauto.core.hal.win32_window import list_windows
from jyauto.core.paths import is_frozen
from jyauto.core.updater.github_updater import ReleaseInfo, launch_self_replace_and_restart
from jyauto.tasks import build_default_registry
from .overlay import StatusOverlay
from .update_worker import UpdateCheckWorker, UpdateDownloadWorker
from .worker import PlanWorker

_FILE_LOGGER = logging.getLogger("jyauto")

# Page keys that map directly to a single runnable task when pressing F6
PAGE_TO_TASK_ID: dict[str, tuple[str, str]] = {
    "qte": ("auto_qte", "QTE 按键助手"),
    "tuanlian": ("tuanlian", "团练"),
    "shouye": ("shouye", "授业"),
    "labiao": ("labiao", "拉镖"),
    "idle_hang": ("idle_hang", "挂机与摆摊"),
    "env_init": ("env_init", "初始环境自检"),
}


class MainWindow(QMainWindow):
    """Feature-first desktop control plane for jyauto."""

    def __init__(self, project_root: Path) -> None:
        super().__init__()
        self.project_root = project_root
        self.profile_path = project_root / "configs" / "default_profile.json"
        self.profile = (
            ProfileConfig.load(self.profile_path)
            if self.profile_path.exists()
            else ProfileConfig()
        )
        self.registry = build_default_registry()
        self.windows: list[WindowInfo] = []
        self.worker: PlanWorker | None = None
        self.hotkey_mgr = Win32GlobalHotkeyManager()
        self._update_check_worker: UpdateCheckWorker | None = None
        self._update_dl_worker: UpdateDownloadWorker | None = None
        self._progress_dlg: QProgressDialog | None = None
        self._picker_window: Any = None
        self._current_page_key: str = "qte"
        self._page_indices: dict[str, int] = {}
        self._log_buffer: list[tuple[str, str, str]] = []  # (timestamp, level, message)

        hk = self.profile.global_settings.hotkeys
        self.overlay = StatusOverlay(
            hotkey_hint=f"{hk.start} 启动 | {hk.stop} 停止 | {hk.pause_resume} 暂停"
        )

        self.setWindowTitle(f"jyauto v{__version__} — 九阴真经视觉自动化助手")
        self.resize(1080, 680)

        self._build_ui()
        self._refresh_windows()
        self._load_all_configs_to_ui()
        self._select_nav_page("qte")

        if not is_admin():
            self._append_log(
                "WARN",
                "当前未以管理员身份运行！若游戏以管理员权限启动，按键/鼠标可能被 Windows UIPI 拦截。",
            )
        self._check_for_updates(silent=True)

    # ------------------------------------------------------------------ UI Build
    def _build_ui(self) -> None:
        central = QWidget()
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(8, 8, 8, 4)
        root_layout.setSpacing(8)

        # --- Top Global Control Bar (Clean & Focused) ---
        top_bar = QHBoxLayout()
        top_bar.addWidget(QLabel("窗口:"))
        self.window_combo = QComboBox()
        self.window_combo.setMinimumWidth(220)
        top_bar.addWidget(self.window_combo)

        btn_refresh = QPushButton("刷新")
        btn_refresh.clicked.connect(self._refresh_windows)
        top_bar.addWidget(btn_refresh)

        top_bar.addSpacing(8)
        top_bar.addWidget(QLabel("模式:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("前台稳定 (Foreground)", OperationMode.FOREGROUND)
        self.mode_combo.addItem("后台实验 (Background)", OperationMode.BACKGROUND)
        self.mode_combo.addItem("离线模拟 (Mock)", OperationMode.MOCK)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        top_bar.addWidget(self.mode_combo)

        top_bar.addStretch()

        self.chk_overlay = QCheckBox("悬浮窗")
        self.chk_overlay.toggled.connect(self._toggle_overlay)
        top_bar.addWidget(self.chk_overlay)

        self.btn_update = QPushButton("检查更新")
        self.btn_update.clicked.connect(lambda: self._check_for_updates(silent=False))
        top_bar.addWidget(self.btn_update)

        hk = self.profile.global_settings.hotkeys
        self.btn_start = QPushButton(f"▶ 启动 ({hk.start})")
        self.btn_start.clicked.connect(self._start_current)
        top_bar.addWidget(self.btn_start)

        self.btn_pause = QPushButton(f"⏸ 暂停 ({hk.pause_resume})")
        self.btn_pause.setEnabled(False)
        self.btn_pause.clicked.connect(self._toggle_pause)
        top_bar.addWidget(self.btn_pause)

        self.btn_stop = QPushButton(f"■ 停止 ({hk.stop})")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._stop_plan)
        top_bar.addWidget(self.btn_stop)

        root_layout.addLayout(top_bar)

        # --- Main Body: Left Navigation Tree + Right Feature Stack ---
        body = QHBoxLayout()
        body.setSpacing(10)

        self.nav_tree = QTreeWidget()
        self.nav_tree.setHeaderHidden(True)
        self.nav_tree.setFixedWidth(195)
        self.nav_tree.currentItemChanged.connect(self._on_tree_item_changed)
        body.addWidget(self.nav_tree)

        self.pages = QStackedWidget()
        body.addWidget(self.pages, stretch=1)
        root_layout.addLayout(body, stretch=1)

        self._register_pages()
        self.setCentralWidget(central)

        # --- Bottom Single-Line Status Bar ---
        status_bar = QStatusBar()
        self.status_label = QLabel("空闲 | 按 F6 启动当前功能")
        status_bar.addWidget(self.status_label, 1)
        self.setStatusBar(status_bar)

    def _register_pages(self) -> None:
        nav_spec: list[tuple[str, list[tuple[str, str, QWidget]]]] = [
            (
                "核心日常",
                [
                    ("qte", "★ QTE 按键助手", self._build_qte_page()),
                    ("tuanlian", "团练", self._build_tuanlian_page()),
                    ("shouye", "授业", self._build_shouye_page()),
                    ("labiao", "拉镖", self._build_labiao_page()),
                    ("idle_hang", "挂机与摆摊", self._build_hang_page()),
                ],
            ),
            (
                "基础设置",
                [
                    ("env_init", "初始环境自检", self._build_env_page()),
                    ("settings", "全局设置", self._build_settings_page()),
                    ("picker", "模板与 ROI 采集", self._build_picker_page()),
                ],
            ),
            (
                "运行监控",
                [
                    ("logs", "运行日志", self._build_logs_page()),
                ],
            ),
            (
                "自动化编排 (后置)",
                [
                    ("plan", "执行计划 (jiHua)", self._build_plan_page()),
                ],
            ),
        ]

        self._nav_items: dict[str, QTreeWidgetItem] = {}
        for group_title, children in nav_spec:
            group_item = QTreeWidgetItem([group_title])
            group_item.setFlags(group_item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            self.nav_tree.addTopLevelItem(group_item)
            for key, label, widget in children:
                idx = self.pages.addWidget(widget)
                self._page_indices[key] = idx
                child = QTreeWidgetItem([label])
                child.setData(0, Qt.ItemDataRole.UserRole, key)
                group_item.addChild(child)
                self._nav_items[key] = child
            group_item.setExpanded(True)

    # ------------------------------------------------------------------ Feature Pages
    def _build_header_banner(self, title: str, badge: str, hint: str) -> QWidget:
        box = QGroupBox()
        v = QVBoxLayout(box)
        v.setContentsMargins(10, 8, 10, 8)
        top = QLabel(f"<b>{title}</b>  <span style='color:#2E7D32;'>[{badge}]</span>")
        sub = QLabel(hint)
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #555;")
        v.addWidget(top)
        v.addWidget(sub)
        return box

    def _build_qte_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            self._build_header_banner(
                "QTE 按键助手（↑↓←→JKL）",
                "已就绪 · 优先实测",
                "团练 / 授业共享核心引擎。切到本页后按 F6 即可开始高频监听 QTE 按键条，按 F7 随时停止。",
            )
        )

        form_box = QGroupBox("识别与按键参数")
        form = QFormLayout(form_box)

        self.qte_preset_combo = QComboBox()
        self.qte_preset_combo.addItem("原创 PNG (assets/templates/dailies/qte_*.png)", "default")
        self.qte_preset_combo.addItem("兼容 BMP (团练-上/下/左/右/j/k/l.bmp)", "legacy_bmp")
        form.addRow("模板预设:", self.qte_preset_combo)

        self.qte_thresh = QDoubleSpinBox()
        self.qte_thresh.setRange(0.50, 0.99)
        self.qte_thresh.setSingleStep(0.02)
        self.qte_thresh.setValue(0.85)
        form.addRow("匹配阈值:", self.qte_thresh)

        self.qte_confirm_frames = QSpinBox()
        self.qte_confirm_frames.setRange(1, 5)
        self.qte_confirm_frames.setValue(2)
        form.addRow("连续确认帧数 (防抖):", self.qte_confirm_frames)

        self.qte_cooldown = QDoubleSpinBox()
        self.qte_cooldown.setRange(0.2, 10.0)
        self.qte_cooldown.setSingleStep(0.1)
        self.qte_cooldown.setValue(1.5)
        self.qte_cooldown.setSuffix(" 秒")
        form.addRow("整轮完成后冷却:", self.qte_cooldown)

        self.qte_interval = QSpinBox()
        self.qte_interval.setRange(15, 300)
        self.qte_interval.setValue(65)
        self.qte_interval.setSuffix(" ms")
        form.addRow("单键间隔:", self.qte_interval)

        self.qte_corner_mask = QCheckBox("启用四角透明色掩码匹配（推荐，兼容异形图标）")
        self.qte_corner_mask.setChecked(True)
        form.addRow("掩码策略:", self.qte_corner_mask)

        btn_row = QHBoxLayout()
        btn_save = QPushButton("保存本页参数")
        btn_save.clicked.connect(self._save_profile)
        btn_row.addWidget(btn_save)

        btn_open_picker = QPushButton("去「模板与 ROI 采集」测试/采集 7 键图标")
        btn_open_picker.clicked.connect(lambda: self._select_nav_page("picker"))
        btn_row.addWidget(btn_open_picker)
        btn_row.addStretch()
        form.addRow("", btn_row)
        layout.addWidget(form_box)

        self.qte_live_label = QLabel("实时状态: 等待启动 (按 F6 启动 QTE 监听)")
        self.qte_live_label.setStyleSheet("padding: 6px; background: #F3F6FA; border-radius: 4px;")
        layout.addWidget(self.qte_live_label)
        layout.addStretch()
        return page

    def _build_tuanlian_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            self._build_header_banner(
                "团练",
                "骨架就绪 · 待接 QTE 实测",
                "支持单人团练或团练附近聊天自动申请加入，内部直接复用 QTE 按键引擎。",
            )
        )
        form_box = QGroupBox("团练参数")
        form = QFormLayout(form_box)
        self.tl_solo = QCheckBox("单人团练模式")
        self.tl_solo.setChecked(True)
        form.addRow("模式:", self.tl_solo)
        self.tl_count = QSpinBox()
        self.tl_count.setRange(1, 20)
        self.tl_count.setValue(4)
        form.addRow("目标次数:", self.tl_count)
        btn_save = QPushButton("保存参数")
        btn_save.clicked.connect(self._save_profile)
        form.addRow("", btn_save)
        layout.addWidget(form_box)
        layout.addStretch()
        return page

    def _build_shouye_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            self._build_header_banner(
                "授业",
                "骨架就绪",
                "在指定场景自动寻路授业高人并完成授业 QTE。",
            )
        )
        form_box = QGroupBox("授业参数")
        form = QFormLayout(form_box)
        self.sy_scene = QComboBox()
        self.sy_scene.addItems(["成都", "苏州", "洛阳", "燕京", "金陵"])
        form.addRow("当前场景:", self.sy_scene)
        self.sy_count = QSpinBox()
        self.sy_count.setRange(1, 20)
        self.sy_count.setValue(8)
        form.addRow("目标次数:", self.sy_count)
        btn_save = QPushButton("保存参数")
        btn_save.clicked.connect(self._save_profile)
        form.addRow("", btn_save)
        layout.addWidget(form_box)
        layout.addStretch()
        return page

    def _build_labiao_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            self._build_header_banner(
                "拉镖",
                "骨架就绪",
                "支持苏州/成都/燕京/洛阳/金陵五大主城自动识别与护送。",
            )
        )
        form_box = QGroupBox("拉镖参数")
        form = QFormLayout(form_box)
        self.lb_count = QSpinBox()
        self.lb_count.setRange(1, 50)
        self.lb_count.setValue(5)
        form.addRow("目标轮次:", self.lb_count)
        self.lb_invite = QLineEdit()
        self.lb_invite.setPlaceholderText("角色A+角色B（留空不邀请）")
        form.addRow("打完 BOSS 邀请:", self.lb_invite)
        self.lb_raid = QCheckBox("队伍转团队")
        form.addRow("", self.lb_raid)
        self.lb_shout = QCheckBox("打完自动喊话")
        form.addRow("", self.lb_shout)
        self.lb_keep_party = QCheckBox("队伍不解散")
        form.addRow("", self.lb_keep_party)
        btn_save = QPushButton("保存参数")
        btn_save.clicked.connect(self._save_profile)
        form.addRow("", btn_save)
        layout.addWidget(form_box)
        layout.addStretch()
        return page

    def _build_hang_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            self._build_header_banner(
                "挂机与在线摆摊",
                "骨架就绪",
                "自动巡检历练状态补吃历练丹，或在线摆摊定点回位。",
            )
        )
        form_box = QGroupBox("挂机参数")
        form = QFormLayout(form_box)
        self.hang_pill = QCheckBox("自动使用历练丹")
        self.hang_pill.setChecked(True)
        form.addRow("", self.hang_pill)
        self.hang_interval = QSpinBox()
        self.hang_interval.setRange(5, 600)
        self.hang_interval.setValue(30)
        self.hang_interval.setSuffix(" 秒")
        form.addRow("巡检间隔:", self.hang_interval)
        btn_save = QPushButton("保存参数")
        btn_save.clicked.connect(self._save_profile)
        form.addRow("", btn_save)
        layout.addWidget(form_box)
        layout.addStretch()
        return page

    def _build_env_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            self._build_header_banner(
                "初始环境自检",
                "基础校验",
                "依次检查游戏分辨率 (1920x1080)、头像与小地图锚点、默认快捷键 B/N/T。切到本页按 F6 即可执行。",
            )
        )
        btn = QPushButton("▶ 立即运行初始环境自检")
        btn.clicked.connect(self._start_current)
        layout.addWidget(btn, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addStretch()
        return page

    def _build_settings_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            self._build_header_banner(
                "全局设置",
                "系统配置",
                "配置安全守卫阈值、全局热键与自定义模板目录。",
            )
        )
        form_box = QGroupBox("守卫与目录")
        form = QFormLayout(form_box)

        self.spin_death_limit = QSpinBox()
        self.spin_death_limit.setRange(1, 100)
        form.addRow("最大死亡次数 (自动停机):", self.spin_death_limit)

        self.spin_popup_limit = QSpinBox()
        self.spin_popup_limit.setRange(1, 50)
        form.addRow("弹窗关闭熔断阈值 (10秒内):", self.spin_popup_limit)

        self.chk_auto_popup = QCheckBox("开启全局弹窗自动清理")
        form.addRow("全局守卫:", self.chk_auto_popup)

        tpl_row = QHBoxLayout()
        self.templates_dir_input = QLineEdit()
        self.templates_dir_input.setPlaceholderText("留空默认使用程序目录下 assets/templates")
        tpl_row.addWidget(self.templates_dir_input)
        btn_browse = QPushButton("浏览...")
        btn_browse.clicked.connect(self._browse_templates_dir)
        tpl_row.addWidget(btn_browse)
        form.addRow("自定义模板目录:", tpl_row)

        hk = self.profile.global_settings.hotkeys
        form.addRow("全局热键:", QLabel(f"启动 = {hk.start}  |  停止 = {hk.stop}  |  暂停 = {hk.pause_resume}"))

        btn_save = QPushButton("保存全局设置")
        btn_save.clicked.connect(self._save_profile)
        form.addRow("", btn_save)
        layout.addWidget(form_box)
        layout.addStretch()
        return page

    def _build_picker_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            self._build_header_banner(
                "模板与 ROI 精采调试工具",
                "识别准确度基石",
                "支持 3 秒延迟抓屏、200%~400% 像素级缩放框选、四角透明掩码实时预览、已保存 ROI 叠加、以及离线一键测试 QTE 全序列识别。",
            )
        )

        self.picker_stats_label = QLabel("")
        layout.addWidget(self.picker_stats_label)

        btn_row = QHBoxLayout()
        btn_launch = QPushButton("🎯 打开模板与 ROI 采集工具")
        btn_launch.setMinimumHeight(38)
        btn_launch.clicked.connect(self._open_asset_picker)
        btn_row.addWidget(btn_launch)

        btn_open_dir = QPushButton("打开模板目录")
        btn_open_dir.clicked.connect(self._open_templates_folder)
        btn_row.addWidget(btn_open_dir)
        btn_row.addStretch()
        layout.addLayout(btn_row)
        layout.addStretch()
        return page

    def _build_logs_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("日志级别筛选:"))
        self.log_filter_combo = QComboBox()
        self.log_filter_combo.addItems(["全部", "INFO", "WARN", "ERROR"])
        self.log_filter_combo.currentTextChanged.connect(self._refresh_log_view)
        bar.addWidget(self.log_filter_combo)
        bar.addStretch()

        btn_open_logs = QPushButton("打开日志文件夹")
        btn_open_logs.clicked.connect(self._open_logs_folder)
        bar.addWidget(btn_open_logs)

        btn_clear = QPushButton("清空显示")
        btn_clear.clicked.connect(self._clear_logs)
        bar.addWidget(btn_clear)
        layout.addLayout(bar)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        layout.addWidget(self.log_view, stretch=1)
        return page

    def _build_plan_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            self._build_header_banner(
                "执行计划 (jiHua)",
                "后置编排",
                "待各项单功能稳定可用后，在此勾选并排序串联成每日一条龙。切到本页按 F6 将按顺序执行已勾选任务。",
            )
        )

        toolbar = QHBoxLayout()
        self.add_task_combo = QComboBox()
        for tid, name in self.registry.list_tasks():
            self.add_task_combo.addItem(f"{name} ({tid})", tid)
        toolbar.addWidget(self.add_task_combo)

        btn_add = QPushButton("+ 添加")
        btn_add.clicked.connect(self._add_plan_step)
        toolbar.addWidget(btn_add)

        btn_up = QPushButton("↑ 上移")
        btn_up.clicked.connect(lambda: self._move_step(-1))
        toolbar.addWidget(btn_up)

        btn_down = QPushButton("↓ 下移")
        btn_down.clicked.connect(lambda: self._move_step(1))
        toolbar.addWidget(btn_down)

        btn_del = QPushButton("删除")
        btn_del.clicked.connect(self._remove_plan_step)
        toolbar.addWidget(btn_del)

        toolbar.addStretch()
        btn_save = QPushButton("保存计划")
        btn_save.clicked.connect(self._save_profile)
        toolbar.addWidget(btn_save)
        layout.addLayout(toolbar)

        self.plan_table = QTableWidget(0, 5)
        self.plan_table.setHorizontalHeaderLabels(["启用", "任务名称", "任务ID", "失败策略", "参数摘要"])
        self.plan_table.horizontalHeader().setStretchLastSection(True)
        self.plan_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        layout.addWidget(self.plan_table, stretch=1)
        return page

    # ------------------------------------------------------------------ Navigation & Config Sync
    def _select_nav_page(self, key: str) -> None:
        item = self._nav_items.get(key)
        if item is not None:
            self.nav_tree.setCurrentItem(item)

    def _on_tree_item_changed(self, current: QTreeWidgetItem | None, _prev: QTreeWidgetItem | None) -> None:
        if current is None:
            return
        key = current.data(0, Qt.ItemDataRole.UserRole)
        if not key or key not in self._page_indices:
            return
        self._current_page_key = key
        self.pages.setCurrentIndex(self._page_indices[key])
        if key == "picker":
            self._update_picker_stats()

        hk = self.profile.global_settings.hotkeys
        if key in PAGE_TO_TASK_ID:
            _, label = PAGE_TO_TASK_ID[key]
            self.btn_start.setText(f"▶ 启动{label} ({hk.start})")
        elif key == "plan":
            self.btn_start.setText(f"▶ 运行执行计划 ({hk.start})")
        else:
            self.btn_start.setText(f"▶ 启动 ({hk.start})")

    def _update_picker_stats(self) -> None:
        tpl_dir = (
            Path(self.profile.templates_dir)
            if self.profile.templates_dir.strip()
            else self.project_root / "assets" / "templates"
        )
        count = sum(1 for p in tpl_dir.rglob("*") if p.suffix.lower() in (".png", ".bmp")) if tpl_dir.exists() else 0
        self.picker_stats_label.setText(f"当前生效模板目录: {tpl_dir}  (共 {count} 张模板图片)")

    def _on_mode_changed(self) -> None:
        mode = self.mode_combo.currentData()
        if isinstance(mode, OperationMode):
            self.profile.operation_mode = mode
            self._append_log("INFO", f"已切换运行模式 -> {mode.value}")

    def _refresh_windows(self) -> None:
        self.window_combo.clear()
        self.windows = list_windows(self.profile.window_title_pattern)
        for w in self.windows:
            self.window_combo.addItem(f"{w.title} ({w.width}x{w.height}) [HWND:{w.hwnd}]", w)
        if not self.windows:
            mock_win = WindowInfo(hwnd=0, title="模拟窗口 (1920x1080)", left=0, top=0, width=1920, height=1080)
            self.windows = [mock_win]
            self.window_combo.addItem(mock_win.title, mock_win)

    def _load_all_configs_to_ui(self) -> None:
        idx = self.mode_combo.findData(self.profile.operation_mode)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        self.spin_death_limit.setValue(self.profile.global_settings.death_max_count)
        self.spin_popup_limit.setValue(self.profile.global_settings.popup_circuit_breaker_limit)
        self.chk_auto_popup.setChecked(self.profile.global_settings.auto_close_popup)
        self.templates_dir_input.setText(self.profile.templates_dir)

        qte_cfg = self.profile.task_configs.get("auto_qte", {})
        p_idx = self.qte_preset_combo.findData(qte_cfg.get("template_preset", "default"))
        if p_idx >= 0:
            self.qte_preset_combo.setCurrentIndex(p_idx)
        self.qte_thresh.setValue(float(qte_cfg.get("threshold", 0.85)))
        self.qte_confirm_frames.setValue(int(qte_cfg.get("confirm_frames", 2)))
        self.qte_cooldown.setValue(float(qte_cfg.get("cooldown_sec", 1.5)))
        self.qte_interval.setValue(int(qte_cfg.get("key_interval_ms", 65)))
        self.qte_corner_mask.setChecked(bool(qte_cfg.get("use_corner_mask", True)))

        tl_cfg = self.profile.task_configs.get("tuanlian", {})
        self.tl_solo.setChecked(bool(tl_cfg.get("solo_mode", True)))
        self.tl_count.setValue(int(tl_cfg.get("target_count", 4)))

        sy_cfg = self.profile.task_configs.get("shouye", {})
        self.sy_scene.setCurrentText(str(sy_cfg.get("scene", "成都")))
        self.sy_count.setValue(int(sy_cfg.get("target_count", 8)))

        lb_cfg = self.profile.task_configs.get("labiao", {})
        self.lb_count.setValue(int(lb_cfg.get("target_count", 5)))
        self.lb_invite.setText("+".join(lb_cfg.get("invite_players", [])))
        self.lb_raid.setChecked(bool(lb_cfg.get("convert_to_raid", False)))
        self.lb_shout.setChecked(bool(lb_cfg.get("auto_shout", False)))
        self.lb_keep_party.setChecked(bool(lb_cfg.get("keep_party", False)))

        hg_cfg = self.profile.task_configs.get("idle_hang", {})
        self.hang_pill.setChecked(bool(hg_cfg.get("auto_use_lilian_pill", True)))
        self.hang_interval.setValue(int(hg_cfg.get("check_interval_seconds", 30)))

        self._load_plan_table()

    def _collect_ui_to_profile(self) -> None:
        self.profile.global_settings.death_max_count = self.spin_death_limit.value()
        self.profile.global_settings.popup_circuit_breaker_limit = self.spin_popup_limit.value()
        self.profile.global_settings.auto_close_popup = self.chk_auto_popup.isChecked()
        self.profile.templates_dir = self.templates_dir_input.text().strip()

        self.profile.task_configs["auto_qte"] = {
            "template_preset": str(self.qte_preset_combo.currentData()),
            "threshold": float(self.qte_thresh.value()),
            "confirm_frames": int(self.qte_confirm_frames.value()),
            "cooldown_sec": float(self.qte_cooldown.value()),
            "key_interval_ms": int(self.qte_interval.value()),
            "use_corner_mask": self.qte_corner_mask.isChecked(),
        }
        self.profile.task_configs["tuanlian"] = {
            "solo_mode": self.tl_solo.isChecked(),
            "target_count": self.tl_count.value(),
        }
        self.profile.task_configs["shouye"] = {
            "scene": self.sy_scene.currentText(),
            "target_count": self.sy_count.value(),
        }
        invites = [p.strip() for p in self.lb_invite.text().split("+") if p.strip()]
        self.profile.task_configs["labiao"] = {
            "target_count": self.lb_count.value(),
            "invite_players": invites,
            "convert_to_raid": self.lb_raid.isChecked(),
            "auto_shout": self.lb_shout.isChecked(),
            "keep_party": self.lb_keep_party.isChecked(),
        }
        self.profile.task_configs["idle_hang"] = {
            "auto_use_lilian_pill": self.hang_pill.isChecked(),
            "check_interval_seconds": self.hang_interval.value(),
        }

        for row, step in enumerate(self.profile.plan):
            item = self.plan_table.item(row, 0)
            if item is not None:
                step.enabled = item.checkState() == Qt.CheckState.Checked

    def _save_profile(self) -> None:
        self._collect_ui_to_profile()
        self.profile.save(self.profile_path)
        self._append_log("INFO", f"配置已保存至 {self.profile_path}")

    def _browse_templates_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择本机模板目录", str(self.project_root))
        if folder:
            self.templates_dir_input.setText(folder)

    def _open_templates_folder(self) -> None:
        self._collect_ui_to_profile()
        tpl_dir = (
            Path(self.profile.templates_dir)
            if self.profile.templates_dir.strip()
            else self.project_root / "assets" / "templates"
        )
        tpl_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(tpl_dir)))

    def _open_logs_folder(self) -> None:
        logs_dir = self.project_root / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(logs_dir)))

    # ------------------------------------------------------------------ Plan Table Ops
    def _load_plan_table(self) -> None:
        self.plan_table.setRowCount(len(self.profile.plan))
        for row, step in enumerate(self.profile.plan):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            chk.setCheckState(Qt.CheckState.Checked if step.enabled else Qt.CheckState.Unchecked)
            self.plan_table.setItem(row, 0, chk)
            self.plan_table.setItem(row, 1, QTableWidgetItem(step.display_name))
            self.plan_table.setItem(row, 2, QTableWidgetItem(step.task))
            self.plan_table.setItem(row, 3, QTableWidgetItem(step.on_error.value))
            self.plan_table.setItem(row, 4, QTableWidgetItem(str(step.params)))

    def _add_plan_step(self) -> None:
        self._collect_ui_to_profile()
        task_id = self.add_task_combo.currentData()
        label = self.add_task_combo.currentText().split(" (")[0]
        params = dict(self.profile.task_configs.get(task_id, {}))
        step = PlanStep(id=f"step_{len(self.profile.plan) + 1}", task=task_id, label=label, params=params)
        self.profile.plan.append(step)
        self._load_plan_table()

    def _remove_plan_step(self) -> None:
        row = self.plan_table.currentRow()
        if 0 <= row < len(self.profile.plan):
            self._collect_ui_to_profile()
            self.profile.plan.pop(row)
            self._load_plan_table()

    def _move_step(self, delta: int) -> None:
        row = self.plan_table.currentRow()
        target = row + delta
        if 0 <= row < len(self.profile.plan) and 0 <= target < len(self.profile.plan):
            self._collect_ui_to_profile()
            self.profile.plan[row], self.profile.plan[target] = self.profile.plan[target], self.profile.plan[row]
            self._load_plan_table()
            self.plan_table.selectRow(target)

    # ------------------------------------------------------------------ Execution & Hotkeys
    def _selected_window(self) -> WindowInfo:
        win = self.window_combo.currentData()
        if isinstance(win, WindowInfo):
            return win
        return WindowInfo(hwnd=0, title="模拟窗口", left=0, top=0, width=1920, height=1080)

    def _start_current(self) -> None:
        """Start the feature currently viewed in the UI (or the full plan if on the Plan page)."""
        self._collect_ui_to_profile()
        key = self._current_page_key
        if key == "plan":
            self._launch_worker(steps_override=None)
            return
        if key in PAGE_TO_TASK_ID:
            task_id, label = PAGE_TO_TASK_ID[key]
            params = dict(self.profile.task_configs.get(task_id, {}))
            step = PlanStep(id=f"single_{task_id}", task=task_id, label=label, enabled=True, params=params)
            self._launch_worker(steps_override=[step])
            return
        # On settings/logs/picker pages, default to starting QTE if user hits F6
        task_id, label = PAGE_TO_TASK_ID["qte"]
        params = dict(self.profile.task_configs.get(task_id, {}))
        step = PlanStep(id="single_auto_qte", task=task_id, label=label, enabled=True, params=params)
        self._launch_worker(steps_override=[step])

    def _launch_worker(self, steps_override: list[PlanStep] | None = None) -> None:
        if self.worker is not None and self.worker.isRunning():
            return

        win = self._selected_window()
        self.worker = PlanWorker(
            profile=self.profile,
            window=win,
            project_root=self.project_root,
            steps_override=steps_override,
        )
        self.worker.log_signal.connect(self._append_log)
        self.worker.step_signal.connect(self._on_step_started)
        self.worker.finished_signal.connect(self._on_worker_finished)

        self.btn_start.setEnabled(False)
        self.btn_pause.setEnabled(True)
        self.btn_stop.setEnabled(True)
        self.worker.start()

    def _toggle_pause(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            paused = self.worker.toggle_pause()
            hk = self.profile.global_settings.hotkeys.pause_resume
            self.btn_pause.setText(f"▶ 继续 ({hk})" if paused else f"⏸ 暂停 ({hk})")
            self._append_log("WARN", "任务已暂停" if paused else "任务已恢复")

    def _stop_plan(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            self.worker.request_stop()
            self._append_log("WARN", "正在停止当前任务...")

    def _on_step_started(self, cur: int, tot: int, name: str) -> None:
        text = f"[{cur}/{tot} {name}]"
        self.status_label.setText(f"运行中 {text}")
        self.overlay.update_status(True, text, "执行中...")

    def _on_worker_finished(self, count: int) -> None:
        hk = self.profile.global_settings.hotkeys
        self.btn_start.setEnabled(True)
        self.btn_pause.setEnabled(False)
        self.btn_pause.setText(f"⏸ 暂停 ({hk.pause_resume})")
        self.btn_stop.setEnabled(False)
        self.status_label.setText(f"空闲 (上次执行 {count} 步) | 按 {hk.start} 启动")
        self.overlay.update_status(False, f"上次执行 {count} 步", f"按 {hk.start} 启动")
        self._append_log("INFO", f"执行结束，共完成 {count} 步。")

    def _open_asset_picker(self) -> None:
        self._collect_ui_to_profile()
        from jyauto.tools.asset_picker import AssetPickerWindow

        self._picker_window = AssetPickerWindow(
            project_root=self.project_root,
            templates_dir_override=self.profile.templates_dir,
            parent=self,
        )
        self._picker_window.show()

    def install_global_hotkeys(self, app: QApplication) -> None:
        hk = self.profile.global_settings.hotkeys
        ok_start = self.hotkey_mgr.register(hk.start, self._on_hotkey_start)
        ok_stop = self.hotkey_mgr.register(hk.stop, self._on_hotkey_stop)
        ok_pause = self.hotkey_mgr.register(hk.pause_resume, self._toggle_pause)
        self.hotkey_mgr.install_qt_filter(app)
        if ok_start or ok_stop:
            self._append_log(
                "INFO",
                f"全局热键已注册: 启动={hk.start}({'成功' if ok_start else '占用'}), "
                f"停止={hk.stop}({'成功' if ok_stop else '占用'}), "
                f"暂停={hk.pause_resume}({'成功' if ok_pause else '占用'})",
            )

    def _on_hotkey_start(self) -> None:
        if self.worker is None or not self.worker.isRunning():
            self._append_log("INFO", "触发全局热键 F6 -> 启动当前功能")
            self._start_current()

    def _on_hotkey_stop(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            self._append_log("WARN", "触发全局热键 F7 -> 停止运行")
            self._stop_plan()

    # ------------------------------------------------------------------ Auto-Updater
    def _check_for_updates(self, silent: bool = False) -> None:
        if self._update_check_worker is not None and self._update_check_worker.isRunning():
            return
        if not silent:
            self._append_log("INFO", "正在检查 GitHub 最新版本...")
        self._update_check_worker = UpdateCheckWorker(silent=silent)
        self._update_check_worker.update_available.connect(self._on_update_available)
        self._update_check_worker.up_to_date.connect(
            lambda ver: QMessageBox.information(self, "检查更新", f"当前已是最新版本 (v{ver})。")
        )
        self._update_check_worker.check_failed.connect(
            lambda err: QMessageBox.warning(self, "检查更新失败", f"无法连接到更新服务器:\n{err}")
        )
        self._update_check_worker.start()

    def _on_update_available(self, info: ReleaseInfo) -> None:
        self._append_log("INFO", f"发现新版本 {info.tag_name} (当前 v{__version__})")
        notes = info.notes[:400] if info.notes else "常规功能迭代与问题修复。"
        reply = QMessageBox.question(
            self,
            "发现新版本",
            f"发现新版本：{info.tag_name}（当前 v{__version__}）\n\n{notes}\n\n是否立即更新？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        if not is_frozen() or not info.download_url:
            if info.html_url:
                QDesktopServices.openUrl(QUrl(info.html_url))
            return

        self._pending_update_asset_name = info.asset_name
        dest_path = self.project_root / f"{info.asset_name}.new"
        self._progress_dlg = QProgressDialog("正在下载新版本...", "取消", 0, 100, self)
        self._progress_dlg.setWindowTitle(f"下载 {info.tag_name}")
        self._progress_dlg.setWindowModality(Qt.WindowModality.WindowModal)
        self._progress_dlg.show()

        self._update_dl_worker = UpdateDownloadWorker(info, dest_path)
        self._update_dl_worker.progress_signal.connect(self._on_update_progress)
        self._update_dl_worker.finished_signal.connect(self._on_update_downloaded)
        self._update_dl_worker.failed_signal.connect(self._on_update_download_failed)
        self._update_dl_worker.start()

    def _on_update_progress(self, downloaded: int, total: int) -> None:
        if self._progress_dlg is None:
            return
        if total > 0:
            self._progress_dlg.setMaximum(100)
            self._progress_dlg.setValue(int(downloaded * 100 / total))
        else:
            self._progress_dlg.setMaximum(0)

    def _on_update_downloaded(self, file_path: str) -> None:
        if self._progress_dlg is not None:
            self._progress_dlg.close()
            self._progress_dlg = None
        try:
            self.hotkey_mgr.unregister_all()
            target_name = getattr(self, "_pending_update_asset_name", None)
            launch_self_replace_and_restart(Path(file_path), target_exe_name=target_name)
            QApplication.quit()
        except Exception as exc:
            QMessageBox.critical(self, "应用更新失败", str(exc))

    def _on_update_download_failed(self, err: str) -> None:
        if self._progress_dlg is not None:
            self._progress_dlg.close()
            self._progress_dlg = None
        QMessageBox.critical(self, "下载失败", f"下载新版本时出错:\n{err}")

    # ------------------------------------------------------------------ Overlay & Logs
    def _toggle_overlay(self, checked: bool) -> None:
        if checked:
            self.overlay.show()
        else:
            self.overlay.hide()

    def _clear_logs(self) -> None:
        self._log_buffer.clear()
        self.log_view.clear()

    def _refresh_log_view(self) -> None:
        flt = self.log_filter_combo.currentText()
        self.log_view.clear()
        for ts, lvl, msg in self._log_buffer:
            if flt == "全部" or lvl == flt:
                self.log_view.appendPlainText(f"{ts} [{lvl}] {msg}")

    def _append_log(self, level: str, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self._log_buffer.append((ts, level, message))
        if len(self._log_buffer) > 2000:
            self._log_buffer = self._log_buffer[-1500:]

        flt = self.log_filter_combo.currentText()
        if flt == "全部" or level == flt:
            self.log_view.appendPlainText(f"{ts} [{level}] {message}")

        self.status_label.setText(f"[{level}] {message[:90]}")
        if "[QTE引擎]" in message:
            self.qte_live_label.setText(f"实时状态: {message}")

        if level == "ERROR":
            _FILE_LOGGER.error(message)
        elif level == "WARN":
            _FILE_LOGGER.warning(message)
        else:
            _FILE_LOGGER.info(message)

        if self.overlay.isVisible():
            self.overlay.detail_label.setText(message[:64])
            self.overlay.adjustSize()

    def closeEvent(self, event: object) -> None:
        self.overlay.close()
        self.hotkey_mgr.unregister_all()
        if self.worker is not None and self.worker.isRunning():
            self.worker.request_stop()
            self.worker.wait(1500)
        super().closeEvent(event)  # type: ignore[arg-type]
