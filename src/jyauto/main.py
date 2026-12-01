"""Application entrypoint for jyauto PySide6 desktop app (supports both dev and PyInstaller EXE)."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from jyauto.core.logging_setup import setup_logging
from jyauto.core.paths import ensure_runtime_files
from jyauto.ui.main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app_root = ensure_runtime_files()
    setup_logging(app_root)
    window = MainWindow(project_root=app_root)
    window.install_global_hotkeys(app)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
