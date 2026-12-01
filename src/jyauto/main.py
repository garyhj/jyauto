"""Application entrypoint for jyauto PySide6 desktop app."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from jyauto.ui.main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    project_root = Path(__file__).resolve().parents[2]
    window = MainWindow(project_root=project_root)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
