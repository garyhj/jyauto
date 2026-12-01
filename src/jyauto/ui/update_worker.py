"""Background Qt workers for checking and downloading GitHub Releases updates."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal

from jyauto import __version__
from jyauto.core.updater.github_updater import (
    DEFAULT_GITHUB_REPO,
    ReleaseInfo,
    check_latest_release,
    download_release_asset,
    is_newer_version,
)


class UpdateCheckWorker(QThread):
    """Checks GitHub Releases in a background thread."""

    update_available = Signal(object)  # ReleaseInfo
    up_to_date = Signal(str)           # current version
    check_failed = Signal(str)         # error message

    def __init__(self, repo: str = DEFAULT_GITHUB_REPO, silent: bool = False) -> None:
        super().__init__()
        self.repo = repo
        self.silent = silent

    def run(self) -> None:
        try:
            info = check_latest_release(repo=self.repo)
            if info is None:
                if not self.silent:
                    self.up_to_date.emit(__version__)
                return
            if is_newer_version(info.version, __version__):
                self.update_available.emit(info)
            elif not self.silent:
                self.up_to_date.emit(__version__)
        except Exception as exc:
            if not self.silent:
                self.check_failed.emit(str(exc))


class UpdateDownloadWorker(QThread):
    """Downloads a new release executable with progress reporting."""

    progress_signal = Signal(int, int)   # (downloaded_bytes, total_bytes)
    finished_signal = Signal(str)        # path to downloaded exe
    failed_signal = Signal(str)          # error message

    def __init__(self, info: ReleaseInfo, dest_path: Path) -> None:
        super().__init__()
        self.info = info
        self.dest_path = dest_path

    def run(self) -> None:
        try:
            out = download_release_asset(
                self.info.download_url,
                self.dest_path,
                on_progress=lambda cur, tot: self.progress_signal.emit(cur, tot),
            )
            self.finished_signal.emit(str(out))
        except Exception as exc:
            self.failed_signal.emit(str(exc))
