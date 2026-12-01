"""Runtime path resolution supporting both source checkout and PyInstaller frozen .exe."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_bundle_root() -> Path:
    """Return read-only bundled resource root (_MEIPASS when frozen, repo root in dev)."""
    if is_frozen() and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parents[3]


def get_app_root() -> Path:
    """Return writable application directory (directory of jyauto.exe when frozen, repo root in dev)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[3]


def ensure_runtime_files() -> Path:
    """Ensure writable configs/ and assets/ exist next to the executable on first frozen launch."""
    app_root = get_app_root()
    if not is_frozen():
        return app_root

    bundle_root = get_bundle_root()
    for folder in ("configs", "assets"):
        src_dir = bundle_root / folder
        dst_dir = app_root / folder
        if src_dir.exists() and not dst_dir.exists():
            shutil.copytree(src_dir, dst_dir)
    return app_root
