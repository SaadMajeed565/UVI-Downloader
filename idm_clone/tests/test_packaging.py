"""Tests for frozen-bundle path resolution and the config-dir migration."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import utils.paths as paths  # noqa: E402
import core.ffmpeg as ffmpeg  # noqa: E402


class TestResourcePath(unittest.TestCase):
    def test_unfrozen_resolves_to_project_root(self):
        with mock.patch.object(paths, "is_frozen", return_value=False):
            resolved = paths.resource_path("extensions", "chrome", "manifest.json")
        self.assertTrue(resolved.is_file(), resolved)
        self.assertEqual(resolved.name, "manifest.json")

    def test_frozen_uses_meipass(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(paths, "is_frozen", return_value=True):
                with mock.patch.object(sys, "_MEIPASS", tmp, create=True):
                    resolved = paths.resource_path("bin", "ffmpeg")
        self.assertEqual(str(resolved), os.path.join(tmp, "bin", "ffmpeg"))

    def test_frozen_without_meipass_falls_back_to_executable_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_exe = os.path.join(tmp, "UVI.exe")
            with mock.patch.object(paths, "is_frozen", return_value=True):
                with mock.patch.object(sys, "_MEIPASS", "", create=True):
                    with mock.patch.object(sys, "executable", fake_exe):
                        resolved = paths.resource_path("bin")
        self.assertEqual(str(resolved), os.path.join(tmp, "bin"))

    def test_is_frozen_reflects_sys_attribute(self):
        with mock.patch.object(sys, "frozen", True, create=True):
            self.assertTrue(paths.is_frozen())


class TestEnsureConfigDir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = self.root / ".uvi"
        self.legacy = self.root / ".idm_clone"

    def _patch(self):
        return [
            mock.patch.object(paths, "CONFIG_DIR", self.config),
            mock.patch.object(paths, "LEGACY_CONFIG_DIR", self.legacy),
        ]

    def _run(self):
        patches = self._patch()
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return paths.ensure_config_dir()

    def test_creates_dir_when_nothing_exists(self):
        result = self._run()
        self.assertTrue(result.is_dir())
        self.assertTrue(self.config.is_dir())

    def test_moves_legacy_directory_whole(self):
        self.legacy.mkdir()
        (self.legacy / "settings.json").write_text('{"theme": "dark"}')
        (self.legacy / "history.db").write_bytes(b"sqlite")
        (self.legacy / "browser_token").write_text("secret")

        self._run()

        self.assertFalse(self.legacy.exists(), "legacy dir should have been moved")
        self.assertTrue((self.config / "settings.json").is_file())
        self.assertTrue((self.config / "history.db").is_file())
        self.assertTrue((self.config / "browser_token").is_file())
        self.assertEqual(
            (self.config / "settings.json").read_text(), '{"theme": "dark"}'
        )

    def test_merges_when_destination_exists_but_is_uninitialised(self):
        # Regression: importing a module can create ~/.uvi before main() runs,
        # which used to make the migration a silent no-op and strand settings.
        self.legacy.mkdir()
        (self.legacy / "settings.json").write_text('{"theme": "dark"}')
        self.config.mkdir()
        (self.config / "history.db").write_bytes(b"newer")

        self._run()

        self.assertTrue((self.config / "settings.json").is_file(), "settings stranded")
        self.assertEqual(
            (self.config / "history.db").read_bytes(), b"newer", "clobbered new state"
        )

    def test_does_not_touch_initialised_destination(self):
        self.config.mkdir()
        (self.config / "settings.json").write_text('{"theme": "light"}')
        self.legacy.mkdir()
        (self.legacy / "settings.json").write_text('{"theme": "dark"}')

        self._run()

        self.assertEqual(
            (self.config / "settings.json").read_text(), '{"theme": "light"}'
        )
        self.assertTrue(self.legacy.is_dir(), "legacy dir should be left alone")

    def test_is_idempotent(self):
        self.legacy.mkdir()
        (self.legacy / "settings.json").write_text("{}")
        self._run()
        first = sorted(p.name for p in self.config.iterdir())
        self._run()
        second = sorted(p.name for p in self.config.iterdir())
        self.assertEqual(first, second)


class TestFfmpegResolver(unittest.TestCase):
    def test_prefers_bundled_binary(self):
        with tempfile.TemporaryDirectory() as tmp:
            bindir = Path(tmp) / "bin"
            bindir.mkdir()
            fake = bindir / "ffmpeg"
            fake.write_text("#!/bin/sh\n")
            fake.chmod(0o755)
            with mock.patch.object(ffmpeg, "bundled_bin_dir", return_value=bindir):
                with mock.patch.object(ffmpeg.shutil, "which", return_value="/usr/bin/ffmpeg"):
                    self.assertEqual(ffmpeg.ffmpeg_path(), str(fake))

    def test_falls_back_to_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            bindir = Path(tmp) / "bin"
            bindir.mkdir()
            with mock.patch.object(ffmpeg, "bundled_bin_dir", return_value=bindir):
                with mock.patch.object(ffmpeg.shutil, "which", return_value="/usr/bin/ffmpeg") as which:
                    self.assertEqual(ffmpeg.ffmpeg_path(), "/usr/bin/ffmpeg")
                    which.assert_called_once_with("ffmpeg")

    def test_ignores_non_executable_bundled_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            bindir = Path(tmp) / "bin"
            bindir.mkdir()
            fake = bindir / "ffmpeg"
            fake.write_text("not executable")
            fake.chmod(0o644)
            with mock.patch.object(ffmpeg, "bundled_bin_dir", return_value=bindir):
                with mock.patch.object(ffmpeg.shutil, "which", return_value=None):
                    self.assertIsNone(ffmpeg.ffmpeg_path())

    def test_available_reflects_resolution(self):
        with mock.patch.object(ffmpeg, "ffmpeg_path", return_value="/usr/bin/ffmpeg"):
            self.assertTrue(ffmpeg.available())
        with mock.patch.object(ffmpeg, "ffmpeg_path", return_value=None):
            self.assertFalse(ffmpeg.available())


class TestSelftestReport(unittest.TestCase):
    def test_selftest_writes_report(self):
        import main

        with tempfile.TemporaryDirectory() as tmp:
            captured = io.StringIO()
            with mock.patch.object(paths, "CONFIG_DIR", Path(tmp)):
                with mock.patch.object(sys, "argv", ["uvi", "--selftest"]):
                    with contextlib.redirect_stdout(captured):
                        main.main()
            self.assertIn("UVI", captured.getvalue())
            report = Path(tmp) / "selftest.json"
            self.assertTrue(report.is_file(), "no report written")
            data = json.loads(report.read_text())
            for key in ("app_name", "frozen", "config_dir", "modules"):
                self.assertIn(key, data)
            for module in ("PySide6", "yt_dlp", "libtorrent", "requests"):
                self.assertIn(module, data["modules"])

    def test_app_name_is_uvi(self):
        import main

        self.assertEqual(main.APP_NAME, "UVI — Download Manager")
        self.assertEqual(main.APP_ID, "UVI")


if __name__ == "__main__":
    unittest.main(verbosity=2)
