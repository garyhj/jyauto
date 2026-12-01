"""PySide6 MainWindow with dual-mode selector, Plan Pipeline editor (jiHua), and log console."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressDialog,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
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


class MainWindow(QMainWindow):
    """Main desktop control plane for jyauto."""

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

        hk = self.profile.global_settings.hotkeys
        self.overlay = StatusOverlay(
            hotkey_hint=f"{hk.start} 启动 | {hk.stop} 停止 | {hk.pause_resume} 暂停"
        )

        self.setWindowTitle(f"jyauto v{__version__} — 九阴真经视觉自动化助手")
        self.resize(1180, 750)

        self._build_ui()
        self._refresh_windows()
        self._load_plan_table()
        self._sync_settings_to_ui()
        if not is_admin():
            self._append_log(
                "WARN",
                "当前未以管理员身份运行！若游戏以管理员权限启动，按键和鼠标操作可能会被 Windows UIPI 拦截。",
            )
        self._check_for_updates(silent=True)

    def _build_ui(self) -> None:
        central = QWidget()
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(8, 8, 8, 8)
        root_layout.setSpacing(8)

        # --- Top Control Bar ---
        top_bar = QHBoxLayout()
        top_bar.addWidget(QLabel("目标窗口:"))
        self.window_combo = QComboBox()
        self.window_combo.setMinimumWidth(230)
        top_bar.addWidget(self.window_combo)

        btn_refresh = QPushButton("刷新窗口")
        btn_refresh.clicked.connect(self._refresh_windows)
        top_bar.addWidget(btn_refresh)

        top_bar.addSpacing(8)
        top_bar.addWidget(QLabel("运行模式:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("前台稳定模式 (Foreground)", OperationMode.FOREGROUND)
        self.mode_combo.addItem("后台实验模式 (Background)", OperationMode.BACKGROUND)
        self.mode_combo.addItem("离线模拟调试 (Mock)", OperationMode.MOCK)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        top_bar.addWidget(self.mode_combo)

        top_bar.addStretch()

        self.chk_overlay = QCheckBox("悬浮窗")
        self.chk_overlay.toggled.connect(self._toggle_overlay)
        top_bar.addWidget(self.chk_overlay)

        self.btn_update = QPushButton("检查更新")
        self.btn_update.clicked.connect(lambda: self._check_for_updates(silent=False))
        top_bar.addWidget(self.btn_update)

        self.btn_picker = QPushButton("模板/ROI采集工具")
        self.btn_picker.clicked.connect(self._open_asset_picker)
        top_bar.addWidget(self.btn_picker)

        self.btn_env_init = QPushButton("一键初始环境")
        self.btn_env_init.clicked.connect(self._run_env_init)
        top_bar.addWidget(self.btn_env_init)

        hk = self.profile.global_settings.hotkeys
        self.btn_start = QPushButton(f"▶ 启动 ({hk.start})")
        self.btn_start.clicked.connect(self._start_plan)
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

        # --- Middle Splitter (Nav + Stacked Pages) & Bottom Log Dock ---
        v_splitter = QSplitter(Qt.Orientation.Vertical)

        body = QWidget()
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)

        self.nav_list = QListWidget()
        self.nav_list.setMaximumWidth(180)
        self.nav_list.addItems(["任务计划 (jiHua)", "初始环境", "全局设置"])
        self.nav_list.currentRowChanged.connect(self._on_nav_changed)
        body_layout.addWidget(self.nav_list)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_plan_page())
        self.pages.addWidget(self._build_env_page())
        self.pages.addWidget(self._build_settings_page())
        body_layout.addWidget(self.pages, stretch=1)

        v_splitter.addWidget(body)

        # --- Bottom Log Panel ---
        log_box = QGroupBox("实时运行监控与日志")
        log_layout = QVBoxLayout(log_box)
        status_row = QHBoxLayout()
        self.status_label = QLabel("状态: 空闲")
        status_row.addWidget(self.status_label)
        status_row.addStretch()
        btn_clear_log = QPushButton("清空日志")
        btn_clear_log.clicked.connect(lambda: self.log_view.clear())
        status_row.addWidget(btn_clear_log)
        log_layout.addLayout(status_row)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        log_layout.addWidget(self.log_view)

        v_splitter.addWidget(log_box)
        v_splitter.setSizes([470, 210])

        root_layout.addWidget(v_splitter, stretch=1)
        self.setCentralWidget(central)
        self.nav_list.setCurrentRow(0)

    def _build_plan_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        toolbar = QHBoxLayout()
        self.add_task_combo = QComboBox()
        for tid, name in self.registry.list_tasks():
            self.add_task_combo.addItem(f"{name} ({tid})", tid)
        toolbar.addWidget(self.add_task_combo)

        btn_add = QPushButton("+ 添加到计划")
        btn_add.clicked.connect(self._add_plan_step)
        toolbar.addWidget(btn_add)

        btn_up = QPushButton("↑ 上移")
        btn_up.clicked.connect(lambda: self._move_step(-1))
        toolbar.addWidget(btn_up)

        btn_down = QPushButton("↓ 下移")
        btn_down.clicked.connect(lambda: self._move_step(1))
        toolbar.addWidget(btn_down)

        btn_del = QPushButton("删除选中")
        btn_del.clicked.connect(self._remove_plan_step)
        toolbar.addWidget(btn_del)

        toolbar.addStretch()
        btn_save = QPushButton("保存配置")
        btn_save.clicked.connect(self._save_profile)
        toolbar.addWidget(btn_save)
        layout.addLayout(toolbar)

        self.plan_table = QTableWidget(0, 5)
        self.plan_table.setHorizontalHeaderLabels(["启用", "任务名称", "任务ID", "失败策略", "参数摘要"])
        self.plan_table.horizontalHeader().setStretchLastSection(True)
        self.plan_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        layout.addWidget(self.plan_table)
        return page

    def _build_env_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        info = QLabel(
            "初始环境自检（EnvInitTask）会依次校验：\n"
            "1. 游戏窗口客户区分辨率（建议 1920x1080，缩放 100%）\n"
            "2. 头像与小地图核心视觉锚点（assets/templates/env_init/）\n"
            "3. 关键快捷键 B(背包)、N(江湖助力)、T(落脚点回城)\n\n"
            "提示：请先在主城场景运行自检；如需测试双模式切换，可在顶部切换前台/后台/模拟模式。"
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        btn = QPushButton("立即运行初始环境自检")
        btn.clicked.connect(self._run_env_init)
        layout.addWidget(btn, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addStretch()
        return page

    def _build_settings_page(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)

        self.spin_death_limit = QSpinBox()
        self.spin_death_limit.setRange(1, 100)
        form.addRow("最大死亡次数（触发自动停止）:", self.spin_death_limit)

        self.spin_popup_limit = QSpinBox()
        self.spin_popup_limit.setRange(1, 50)
        form.addRow("弹窗关闭熔断阈值（10秒内次数）:", self.spin_popup_limit)

        self.chk_auto_popup = QCheckBox("开启全局弹窗自动清理")
        form.addRow("全局守卫:", self.chk_auto_popup)

        btn_save = QPushButton("保存全局设置")
        btn_save.clicked.connect(self._save_profile)
        form.addRow("", btn_save)
        return page

    def _on_nav_changed(self, row: int) -> None:
        if row >= 0:
            self.pages.setCurrentIndex(row)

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

    def _sync_settings_to_ui(self) -> None:
        idx = self.mode_combo.findData(self.profile.operation_mode)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        self.spin_death_limit.setValue(self.profile.global_settings.death_max_count)
        self.spin_popup_limit.setValue(self.profile.global_settings.popup_circuit_breaker_limit)
        self.chk_auto_popup.setChecked(self.profile.global_settings.auto_close_popup)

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

    def _sync_table_to_profile(self) -> None:
        for row, step in enumerate(self.profile.plan):
            item = self.plan_table.item(row, 0)
            if item is not None:
                step.enabled = item.checkState() == Qt.CheckState.Checked
        self.profile.global_settings.death_max_count = self.spin_death_limit.value()
        self.profile.global_settings.popup_circuit_breaker_limit = self.spin_popup_limit.value()
        self.profile.global_settings.auto_close_popup = self.chk_auto_popup.isChecked()

    def _add_plan_step(self) -> None:
        self._sync_table_to_profile()
        task_id = self.add_task_combo.currentData()
        label = self.add_task_combo.currentText().split(" (")[0]
        step = PlanStep(id=f"step_{len(self.profile.plan) + 1}", task=task_id, label=label)
        self.profile.plan.append(step)
        self._load_plan_table()

    def _remove_plan_step(self) -> None:
        row = self.plan_table.currentRow()
        if 0 <= row < len(self.profile.plan):
            self._sync_table_to_profile()
            self.profile.plan.pop(row)
            self._load_plan_table()

    def _move_step(self, delta: int) -> None:
        row = self.plan_table.currentRow()
        target = row + delta
        if 0 <= row < len(self.profile.plan) and 0 <= target < len(self.profile.plan):
            self._sync_table_to_profile()
            self.profile.plan[row], self.profile.plan[target] = self.profile.plan[target], self.profile.plan[row]
            self._load_plan_table()
            self.plan_table.selectRow(target)

    def _save_profile(self) -> None:
        self._sync_table_to_profile()
        self.profile.save(self.profile_path)
        self._append_log("INFO", f"配置已保存至 {self.profile_path}")

    def _selected_window(self) -> WindowInfo:
        win = self.window_combo.currentData()
        if isinstance(win, WindowInfo):
            return win
        return WindowInfo(hwnd=0, title="模拟窗口", left=0, top=0, width=1920, height=1080)

    def _launch_worker(self, steps_override: list[PlanStep] | None = None) -> None:
        if self.worker is not None and self.worker.isRunning():
            QMessageBox.information(self, "提示", "当前已有任务正在运行，请先停止。")
            return

        self._sync_table_to_profile()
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
        self.btn_env_init.setEnabled(False)
        self.btn_pause.setEnabled(True)
        self.btn_stop.setEnabled(True)
        self.worker.start()

    def _start_plan(self) -> None:
        self._launch_worker(steps_override=None)

    def _run_env_init(self) -> None:
        step = PlanStep(id="quick_env_init", task="env_init", label="初始环境自检", enabled=True)
        self._launch_worker(steps_override=[step])

    def _toggle_pause(self) -> None:
        if self.worker is not None:
            paused = self.worker.toggle_pause()
            self.btn_pause.setText("▶ 继续" if paused else "⏸ 暂停")
            self._append_log("WARN", "任务已暂停" if paused else "任务已恢复")

    def _stop_plan(self) -> None:
        if self.worker is not None:
            self.worker.request_stop()
            self._append_log("WARN", "正在请求停止当前计划...")

    def _on_worker_finished(self, count: int) -> None:
        self.btn_start.setEnabled(True)
        self.btn_env_init.setEnabled(True)
        self.btn_pause.setEnabled(False)
        self.btn_pause.setText(f"⏸ 暂停 ({self.profile.global_settings.hotkeys.pause_resume})")
        self.btn_stop.setEnabled(False)
        self.status_label.setText(f"状态: 空闲 (上次执行 {count} 步)")
        self.overlay.update_status(False, f"上次执行 {count} 步", "按 F6 启动计划")
        self._append_log("INFO", f"计划执行结束，共执行 {count} 个步骤。")

    def _open_asset_picker(self) -> None:
        from jyauto.tools.asset_picker import AssetPickerWindow

        self._picker_window = AssetPickerWindow(project_root=self.project_root, parent=self)
        self._picker_window.show()

    def install_global_hotkeys(self, app: QApplication) -> None:
        """Register global Windows hotkeys (default F6 start, F7 stop, F8 pause)."""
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
            self._append_log("INFO", "触发全局热键 -> 启动计划")
            self._start_plan()

    def _on_hotkey_stop(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            self._append_log("WARN", "触发全局热键 -> 停止计划")
            self._stop_plan()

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
        msg = (
            f"发现新版本：{info.tag_name}（当前版本 v{__version__}）\n\n"
            f"更新说明：\n{notes}\n\n"
            "是否立即更新？"
        )
        reply = QMessageBox.question(
            self,
            "发现新版本",
            msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        if not is_frozen() or not info.download_url:
            QMessageBox.information(
                self,
                "打开下载页",
                "当前为源码运行模式（或该 Release 尚未附带 EXE），即将打开 Release 页面；源码模式也可直接 git pull。",
            )
            if info.html_url:
                QDesktopServices.openUrl(QUrl(info.html_url))
            return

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
            launch_self_replace_and_restart(Path(file_path))
            QApplication.quit()
        except Exception as exc:
            QMessageBox.critical(self, "应用更新失败", str(exc))

    def _on_update_download_failed(self, err: str) -> None:
        if self._progress_dlg is not None:
            self._progress_dlg.close()
            self._progress_dlg = None
        QMessageBox.critical(self, "下载失败", f"下载新版本时出错:\n{err}")

    def _on_step_started(self, cur: int, tot: int, name: str) -> None:
        text = f"[{cur}/{tot} {name}]"
        self.status_label.setText(f"状态: 运行中 {text}")
        self.overlay.update_status(True, text, "执行中...")

    def _toggle_overlay(self, checked: bool) -> None:
        if checked:
            self.overlay.show()
        else:
            self.overlay.hide()

    def closeEvent(self, event: object) -> None:
        self.overlay.close()
        self.hotkey_mgr.unregister_all()
        if self.worker is not None and self.worker.isRunning():
            self.worker.request_stop()
            self.worker.wait(1500)
        super().closeEvent(event)  # type: ignore[arg-type]

    def _append_log(self, level: str, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_view.appendPlainText(f"{ts} [{level}] {message}")
        if level == "ERROR":
            _FILE_LOGGER.error(message)
        elif level == "WARN":
            _FILE_LOGGER.warning(message)
        else:
            _FILE_LOGGER.info(message)
        if self.overlay.isVisible():
            self.overlay.detail_label.setText(message[:64])
            self.overlay.adjustSize()
