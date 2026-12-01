"""Rotating file logger and global crash excepthook for frozen executable diagnostics."""

from __future__ import annotations

import logging
import sys
import threading
import traceback
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path


def setup_logging(app_root: Path) -> logging.Logger:
    """Initialize rotating file logger (logs/jyauto.log) and crash hooks (logs/crash.log)."""
    logs_dir = app_root / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger("jyauto")
    logger.setLevel(logging.INFO)

    if not logger.handlers:
        handler = RotatingFileHandler(
            logs_dir / "jyauto.log",
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        handler.setFormatter(formatter)
        logger.addHandler(handler)

    crash_file = logs_dir / "crash.log"

    def _write_crash(prefix: str, exc_type: type[BaseException], exc_val: BaseException, exc_tb: object) -> None:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        tb_text = "".join(traceback.format_exception(exc_type, exc_val, exc_tb))
        entry = f"=== {ts} [{prefix}] ===\n{tb_text}\n"
        try:
            with crash_file.open("a", encoding="utf-8") as fp:
                fp.write(entry)
        except Exception:
            pass
        logger.error("Uncaught exception (%s): %s", prefix, exc_val)

    def _sys_hook(exc_type: type[BaseException], exc_val: BaseException, exc_tb: object) -> None:
        _write_crash("MAIN_THREAD", exc_type, exc_val, exc_tb)
        sys.__excepthook__(exc_type, exc_val, exc_tb)

    def _thread_hook(args: threading.ExceptHookArgs) -> None:
        if args.exc_value is not None:
            _write_crash(f"THREAD:{args.thread.name if args.thread else 'unknown'}", args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook
    return logger
