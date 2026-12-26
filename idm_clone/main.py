import json
import os
import sys

if not getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# QApplication is imported lazily inside main() so that --nmh and --selftest can
# run without the GUI stack: a native-messaging host must start even where
# Qt cannot, and it must never pay for a display connection it does not use.

from utils.paths import bundled_bin_dir, ensure_config_dir, settings_file

APP_NAME = "UVI — Download Manager"
APP_ID = "UVI"
ORG_NAME = "UVI"


def _prepend_bundled_bin():
    """Put bundled ffmpeg/ffprobe ahead of anything on PATH."""
    directory = str(bundled_bin_dir())
    if os.path.isdir(directory):
        os.environ["PATH"] = directory + os.pathsep + os.environ.get("PATH", "")


def _initial_theme():
    try:
        with open(settings_file()) as f:
            return json.load(f).get("theme", "dark")
    except Exception:
        return "dark"


def _selftest():
    """Report how the installed app resolved its paths and tools.

    Useful for verifying a packaged install without a debugger: it exercises the
    same frozen-mode code paths the GUI uses, but never opens a window.
    """
    import json

    from core.ffmpeg import ffmpeg_path, ffprobe_path
    from utils.paths import (
        CONFIG_DIR,
        LEGACY_CONFIG_DIR,
        is_frozen,
        resource_path,
    )

    modules = {}
    for name in ("PySide6", "yt_dlp", "libtorrent", "requests"):
        try:
            module = __import__(name)
            modules[name] = getattr(module, "__version__", "ok")
        except Exception as exc:  # noqa: BLE001 - diagnostic output
            modules[name] = f"MISSING: {type(exc).__name__}: {exc}"

    report = {
        "app_name": APP_NAME,
        "frozen": is_frozen(),
        "python": sys.executable,
        "config_dir": str(CONFIG_DIR),
        "config_dir_exists": CONFIG_DIR.is_dir(),
        "legacy_dir_present": LEGACY_CONFIG_DIR.is_dir(),
        "resource_root": str(resource_path()),
        "extension_bundled": resource_path("extensions", "chrome", "manifest.json").is_file(),
        "ffmpeg": ffmpeg_path(),
        "ffprobe": ffprobe_path(),
        "modules": modules,
    }
    text = json.dumps(report, indent=2)
    print(text)

    # A windowed build has no stdout, so also leave a copy on disk.
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        (CONFIG_DIR / "selftest.json").write_text(text, encoding="utf-8")
    except OSError:
        pass


def _run_native_host():
    """Serve the browser extension over native messaging.

    This must happen before any GUI exists: a frozen build is built with
    console=False, so a stray write to stdout would corrupt the protocol, and
    spawning a full GUI just to relay a download would be absurd.
    """
    from core.browser_integration import Bridge
    from core.native_bridge import run

    return run(bridge=Bridge())


def main():
    if "--selftest" in sys.argv:
        _selftest()
        return

    if "--nmh" in sys.argv:
        ensure_config_dir()
        sys.exit(_run_native_host())

    ensure_config_dir()
    _prepend_bundled_bin()

    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv)
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName(ORG_NAME)

    from ui.theme import set_mode, stylesheet
    from ui.tray import app_icon

    mode = _initial_theme()
    set_mode(mode)
    app.setStyleSheet(stylesheet(mode))

    icon = app_icon()
    app.setWindowIcon(icon)

    from ui.app import MainWindow

    window = MainWindow()
    window.setWindowIcon(icon)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
