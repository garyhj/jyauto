"""Unit tests for global hotkey parsing, GitHub Release updater, and runtime path helpers."""

from __future__ import annotations

import unittest

from jyauto.core.hal.win32_hotkey import MOD_CONTROL, MOD_NOREPEAT, parse_hotkey
from jyauto.core.paths import get_app_root, is_frozen
from jyauto.core.updater.github_updater import (
    is_newer_version,
    parse_release_payload,
    parse_version,
)


class TestUpdaterAndHotkeys(unittest.TestCase):
    def test_parse_hotkeys_f6_f7(self) -> None:
        mods_f6, vk_f6 = parse_hotkey("F6")
        mods_f7, vk_f7 = parse_hotkey("F7")
        mods_ctrl_f7, vk_ctrl_f7 = parse_hotkey("Ctrl+F7")

        self.assertEqual(mods_f6, MOD_NOREPEAT)
        self.assertEqual(vk_f6, 0x75)  # VK_F6
        self.assertEqual(mods_f7, MOD_NOREPEAT)
        self.assertEqual(vk_f7, 0x76)  # VK_F7
        self.assertEqual(mods_ctrl_f7, MOD_NOREPEAT | MOD_CONTROL)
        self.assertEqual(vk_ctrl_f7, 0x76)

    def test_version_comparison(self) -> None:
        self.assertEqual(parse_version("v0.1.2"), (0, 1, 2))
        self.assertTrue(is_newer_version("v0.1.1", "0.1.0"))
        self.assertTrue(is_newer_version("v0.2.0", "0.1.9"))
        self.assertFalse(is_newer_version("v0.1.0", "0.1.0"))
        self.assertFalse(is_newer_version("v0.0.9", "0.1.0"))

    def test_parse_release_payload(self) -> None:
        payload = {
            "tag_name": "v0.1.4",
            "html_url": "https://github.com/garyhj/jyauto/releases/tag/v0.1.4",
            "body": "带版本号命名",
            "assets": [
                {
                    "name": "jyauto-v0.1.4.exe",
                    "browser_download_url": "https://github.com/garyhj/jyauto/releases/download/v0.1.4/jyauto-v0.1.4.exe",
                }
            ],
        }
        info = parse_release_payload(payload)
        self.assertIsNotNone(info)
        assert info is not None
        self.assertEqual(info.version, "0.1.4")
        self.assertEqual(info.asset_name, "jyauto-v0.1.4.exe")
        self.assertTrue(info.download_url.endswith("jyauto-v0.1.4.exe"))

    def test_dev_runtime_paths(self) -> None:
        self.assertFalse(is_frozen())
        self.assertTrue((get_app_root() / "pyproject.toml").exists())

    def test_admin_and_file_logging(self) -> None:
        import tempfile
        from pathlib import Path

        from jyauto.core.hal.win32_admin import is_admin
        from jyauto.core.logging_setup import setup_logging

        self.assertIsInstance(is_admin(), bool)
        with tempfile.TemporaryDirectory() as tmp:
            logger = setup_logging(Path(tmp))
            try:
                logger.info("hello log")
                self.assertTrue((Path(tmp) / "logs" / "jyauto.log").is_file())
            finally:
                for handler in list(logger.handlers):
                    handler.close()
                    logger.removeHandler(handler)


if __name__ == "__main__":
    unittest.main()
