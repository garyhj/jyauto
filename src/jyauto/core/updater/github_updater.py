"""GitHub Releases auto-updater with streaming download and Windows self-replace launcher."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from jyauto import __version__
from jyauto.core.paths import is_frozen

DEFAULT_GITHUB_REPO = "garyhj/jyauto"
DEFAULT_ASSET_NAME = "jyauto.exe"


@dataclass(frozen=True, slots=True)
class ReleaseInfo:
    version: str
    tag_name: str
    html_url: str
    download_url: str
    asset_name: str
    notes: str


def parse_version(ver: str) -> tuple[int, ...]:
    """Parse 'v0.1.2' or '0.1.2' into a comparable integer tuple."""
    nums = re.findall(r"\d+", ver)
    return tuple(int(n) for n in nums) if nums else (0,)


def is_newer_version(latest: str, current: str = __version__) -> bool:
    return parse_version(latest) > parse_version(current)


def parse_release_payload(payload: dict, asset_name: str = DEFAULT_ASSET_NAME) -> ReleaseInfo | None:
    tag = str(payload.get("tag_name", "")).strip()
    if not tag:
        return None
    version = tag.lstrip("vV")
    html_url = str(payload.get("html_url", ""))
    notes = str(payload.get("body", "") or "").strip()

    download_url = ""
    matched_name = asset_name
    for asset in payload.get("assets", []) or []:
        name = str(asset.get("name", ""))
        lower = name.lower()
        if lower.endswith(".exe"):
            download_url = str(asset.get("browser_download_url", ""))
            matched_name = name
            if lower.startswith("jyauto"):
                break

    return ReleaseInfo(
        version=version,
        tag_name=tag,
        html_url=html_url,
        download_url=download_url,
        asset_name=matched_name,
        notes=notes,
    )


def check_latest_release(
    repo: str = DEFAULT_GITHUB_REPO,
    asset_name: str = DEFAULT_ASSET_NAME,
    timeout_sec: float = 8.0,
) -> ReleaseInfo | None:
    """Query GitHub Releases API for the latest release metadata."""
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"jyauto/{__version__}",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return parse_release_payload(payload, asset_name=asset_name)


def download_release_asset(
    download_url: str,
    dest_path: Path,
    on_progress: Callable[[int, int], None] | None = None,
    timeout_sec: float = 60.0,
) -> Path:
    """Stream-download the release binary to dest_path with optional progress callback."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(
        download_url,
        headers={"User-Agent": f"jyauto/{__version__}"},
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        downloaded = 0
        with dest_path.open("wb") as out:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if on_progress:
                    on_progress(downloaded, total)
    return dest_path


def launch_self_replace_and_restart(new_exe_path: Path, target_exe_name: str | None = None) -> None:
    """Spawn a Windows batch script that removes the old exe, moves the versioned new exe into place, and relaunches."""
    if sys.platform != "win32" or not is_frozen():
        raise RuntimeError("自动替换仅在 Windows 打包 EXE 模式下支持")

    current_exe = Path(sys.executable).resolve()
    target_exe = (
        current_exe.parent / target_exe_name
        if target_exe_name
        else current_exe
    )
    bat_path = current_exe.parent / "_jyauto_apply_update.bat"
    pid = os.getpid()

    cleanup_old = (
        f"if exist \"{current_exe}\" del /F /Q \"{current_exe}\" >nul\r\n"
        if target_exe != current_exe
        else ""
    )

    script = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        ":wait_loop\r\n"
        f"tasklist /FI \"PID eq {pid}\" 2>NUL | find /I \"{pid}\" >NUL\r\n"
        "if not errorlevel 1 (\r\n"
        "  timeout /t 1 /nobreak >nul\r\n"
        "  goto wait_loop\r\n"
        ")\r\n"
        f"{cleanup_old}"
        f"move /Y \"{new_exe_path}\" \"{target_exe}\" >nul\r\n"
        f"start \"\" \"{target_exe}\"\r\n"
        "del \"%~f0\" & exit\r\n"
    )
    bat_path.write_text(script, encoding="utf-8")
    subprocess.Popen(
        ["cmd.exe", "/c", str(bat_path)],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        close_fds=True,
    )
