"""Tests for yt-dlp self-updating, especially in a packaged build.

    python tests/test_updater_frozen.py
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core.updater as updater  # noqa: E402


def write_fake_ytdlp(root, version, marker):
    """Create an importable yt_dlp package with a known version and marker."""
    package = os.path.join(root, "yt_dlp")
    os.makedirs(package, exist_ok=True)
    with open(os.path.join(package, "__init__.py"), "w") as f:
        f.write(f'__version__ = "{version}"\nMARKER = "{marker}"\n')
    with open(os.path.join(package, "options.py"), "w") as f:
        f.write(f"def sentinel():\n    return {marker!r}\n")
    return package


class TestFrozenGating(unittest.TestCase):
    def test_is_frozen_reflects_sys(self):
        with mock.patch.object(sys, "frozen", True, create=True):
            self.assertTrue(updater.is_frozen())
        with mock.patch.object(sys, "frozen", False, create=True):
            self.assertFalse(updater.is_frozen())

    def test_pip_strategies_are_skipped_when_frozen(self):
        engine = updater.UpdateEngine()
        with mock.patch.object(sys, "frozen", True, create=True):
            for method in (engine._update_via_pip, engine._update_via_pypi_wheel):
                ok, error = method()
                self.assertFalse(ok, method.__name__)
                self.assertIn("packaged build", error)

    def test_pip_strategies_do_not_spawn_a_subprocess_when_frozen(self):
        engine = updater.UpdateEngine()
        with mock.patch.object(sys, "frozen", True, create=True):
            with mock.patch.object(updater.subprocess, "run") as run:
                engine._update_via_pip()
                engine._update_via_pypi_wheel()
        run.assert_not_called()

    def test_bundled_reload_does_not_claim_success_when_frozen(self):
        engine = updater.UpdateEngine()
        with mock.patch.object(sys, "frozen", True, create=True):
            ok, error = engine._update_via_bundle()
        self.assertFalse(ok)
        self.assertIn("read-only", error)

    def test_frozen_chain_excludes_the_bundled_reload(self):
        engine = updater.UpdateEngine()
        with mock.patch.object(sys, "frozen", True, create=True):
            self.assertEqual(engine._strategy_names(), ["pip", "PyPI wheel", "GitHub release"])
        with mock.patch.object(sys, "frozen", False, create=True):
            self.assertIn("bundled fallback", engine._strategy_names())


class TestLoadUpdatedYtdlp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.real = updater.VENDOR_YTDLP
        updater.VENDOR_YTDLP = os.path.join(self.root, "vendor_ytdlp")
        self.addCleanup(self._restore)

        self.addCleanup(self._reload_real_ytdlp)
        import yt_dlp

        self.original = yt_dlp

    def _restore(self):
        updater.VENDOR_YTDLP = self.real

    def _reload_real_ytdlp(self):
        # Put the interpreter's own yt_dlp back for the next test.
        import importlib

        for key in [k for k in list(sys.modules) if k == "yt_dlp" or k.startswith("yt_dlp.")]:
            del sys.modules[key]
        sys.path.insert(0, os.path.dirname(self.original.__file__))
        importlib.import_module("yt_dlp")

    def test_reports_failure_when_nothing_was_unpacked(self):
        ok, error = updater.load_updated_ytdlp()
        self.assertFalse(ok)
        self.assertIn("no updated yt-dlp", error)

    def test_loads_the_vendored_copy_and_reports_its_version(self):
        write_fake_ytdlp(updater.VENDOR_YTDLP, "2026.01.01", "vendored")
        ok, version = updater.load_updated_ytdlp()
        self.assertTrue(ok, version)
        self.assertEqual(version, "2026.01.01")
        import yt_dlp

        self.assertEqual(yt_dlp.__version__, "2026.01.01")

    def test_shadowed_consumers_are_repointed(self):
        """A module that did `import yt_dlp` earlier must see the new copy."""
        import core.media_downloader as md

        # Pretend media_downloader already bound the bundled module.
        original = md.yt_dlp
        md.yt_dlp = self.original
        self.addCleanup(setattr, md, "yt_dlp", original)

        write_fake_ytdlp(updater.VENDOR_YTDLP, "2026.02.02", "vendored")
        ok, _ = updater.load_updated_ytdlp()
        self.assertTrue(ok)

        self.assertIsNot(md.yt_dlp, self.original)
        self.assertEqual(md.yt_dlp.MARKER, "vendored")

    def test_broken_vendored_copy_is_reported_not_raised(self):
        package = os.path.join(updater.VENDOR_YTDLP, "yt_dlp")
        os.makedirs(package, exist_ok=True)
        with open(os.path.join(package, "__init__.py"), "w") as f:
            f.write("raise RuntimeError('corrupt download')\n")

        ok, error = updater.load_updated_ytdlp()
        self.assertFalse(ok)
        self.assertIn("corrupt download", error)

    def test_stale_submodules_are_evicted(self):
        write_fake_ytdlp(updater.VENDOR_YTDLP, "2026.03.03", "vendored")
        ok, _ = updater.load_updated_ytdlp()
        self.assertTrue(ok)
        # A submodule from the previous copy must not shadow the new one.
        import yt_dlp.options

        self.assertEqual(yt_dlp.options.sentinel(), "vendored")

    def test_installed_version_reflects_the_swap(self):
        write_fake_ytdlp(updater.VENDOR_YTDLP, "2026.04.04", "vendored")
        ok, _ = updater.load_updated_ytdlp()
        self.assertTrue(ok)
        self.assertEqual(updater.UpdateEngine()._get_installed_ytdlp(), "2026.04.04")


if __name__ == "__main__":
    unittest.main(verbosity=2)
