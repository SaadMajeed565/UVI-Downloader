"""Headless GUI tests -- runs on the offscreen Qt platform.

    python tests/test_dialogs.py
"""

import os
import sys
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication

from core.media_detector import build_stream_rows

from ui.theme import set_mode, stylesheet

_APP = QApplication.instance() or QApplication([])
set_mode("dark")
_APP.setStyleSheet(stylesheet("dark"))

from ui.app import MainWindow
from ui.dialogs import AddUrlDialog, SettingsDialog

# MainWindow() auto-starts the browser integration on the fixed port 27121.
# If that port is busy it shows a modal QMessageBox, which can never be
# dismissed on the offscreen platform and wedges the whole suite.
ui_app_module = sys.modules["ui.app"]
ui_app_module.DEFAULTS["browser_integration"] = False

_window = MainWindow()
_window.show()
for _ in range(5):
    _APP.processEvents()


def _pump(n=30):
    for _ in range(n):
        _APP.processEvents()


_DIALOGS = []


def _dialog(**kw):
    kw.setdefault("default_dir", "/tmp")
    kw.setdefault("default_segments", 4)
    d = AddUrlDialog(_window, **kw)
    _DIALOGS.append(d)
    return d


def test_analyze_dispatches_async_job():
    """Regression: _analyze used self._run_async, which does not exist."""
    d = _dialog()
    # Stub the detector: the point of this test is the dispatch, not the
    # network. A real fetch leaks into later tests via the thread pool and
    # blocks the process at exit.
    d._detect = lambda url: {"type": "direct", "filename": "file.zip", "size": 1}
    d.url_edit.setText("https://example.com/file.zip")
    d._analyze()
    _pump()
    d.reject()


def test_detected_torrent_shows_tab():
    d = _dialog()
    d.show()
    d._on_detected(d._seq, {"type": "torrent"})
    _pump(3)
    assert d.tabs.isVisible()
    assert d._kind == "torrent"
    d.reject()


def test_detected_media_shows_tab_and_presets():
    d = _dialog()
    d.show()
    d._on_detected(
        d._seq,
        {
            "type": "media",
            "info": {
                "title": "Clip",
                "formats": [
                    {"format_id": "137", "ext": "mp4", "height": 1080},
                    {"format_id": "140", "ext": "m4a"},
                ],
            },
            "presets": [("1080p mp4", "137", "mp4")],
        },
    )
    _pump(3)
    assert d.tabs.isVisible()
    assert d._kind == "media"
    d.reject()


def test_playlist_applies():
    d = _dialog()
    d.show()
    d._on_detected(
        d._seq,
        {
            "type": "playlist",
            "info": {
                "title": "PL",
                "count": 1,
                "entries": [{"url": "https://x/1", "title": "one"}],
            },
        },
    )
    _pump(3)
    assert d.tabs.isVisible()
    assert d._kind == "playlist"
    d.reject()


def test_closing_dialog_mid_job_is_safe():
    """A job finishing after its dialog is gone must not raise."""
    d = _dialog()
    # Same reason as above: never let a real request outlive the dialog.
    d._detect = lambda url: {"type": "direct", "filename": "slow.zip", "size": 1}
    d.url_edit.setText("https://example.com/slow.zip")
    d._analyze()
    d.close()          # destroy the window mid-flight
    del d
    _pump(60)


def test_settings_dialog_roundtrip():
    s = SettingsDialog(_window, dict(_window.settings), _window.save_settings,
                       _window.updater)
    result = s.result_settings()
    assert isinstance(result, dict)
    for key in ("download_dir", "auto_shutdown", "browser_integration",
                "clipboard_monitor", "max_concurrent"):
        assert key in result, key
    s.reject()


def test_settings_check_updates_dispatch():
    s = SettingsDialog(_window, dict(_window.settings), _window.save_settings,
                       _window.updater)
    s._check_updates()
    _pump()
    s.reject()


def test_settings_result_settings_does_not_mutate_source():
    original = dict(_window.settings)
    s = SettingsDialog(_window, dict(_window.settings), _window.save_settings,
                       _window.updater)
    s.result_settings()
    assert _window.settings == original
    s.reject()


def _media_formats():
    return [
        {"format_id": "137", "ext": "mp4", "vcodec": "avc1.640028", "acodec": "mp4a.40.2",
         "height": 1080, "width": 1920, "fps": 60, "filesize": 45200000},
        {"format_id": "136", "ext": "mp4", "vcodec": "avc1.4d401f", "acodec": "mp4a.40.2",
         "height": 720, "width": 1280, "fps": 30, "filesize": 22000000},
        {"format_id": "140", "ext": "m4a", "vcodec": "none", "acodec": "mp4a.40.2",
         "abr": 128, "filesize": 3100000},
    ]


def _detect_media(d, title="Big Buck Bunny"):
    d._on_detected(d._seq, {
        "type": "media",
        "info": {"title": title, "duration": 60},
        "presets": build_stream_rows({"formats": _media_formats()}),
    })
    _pump(3)


def _selectable(d):
    return [r for r in range(d.quality_list.count())
            if d.quality_list.item(r).data(256) != "header"]


def test_resolution_is_appended_to_auto_filename():
    """Two resolutions of one video must not share a name."""
    d = _dialog()
    d._detect = lambda url: {
        "type": "media",
        "info": {"title": "Big Buck Bunny"},
        "presets": build_stream_rows({"formats": _media_formats()}),
    }
    d.url_edit.setText("https://example.com/v")
    d._analyze()
    _pump()
    names = []
    for row in _selectable(d):
        d.quality_list.setCurrentRow(row)
        _pump(2)
        names.append(d.name_edit.text())
    assert names == ["Big Buck Bunny [1080p]",
                     "Big Buck Bunny [720p]",
                     "Big Buck Bunny [128 kbps]"], names
    assert len(set(names)) == 3, "resolutions still collide"
    d.reject()


def test_user_edited_filename_is_never_overwritten():
    d = _dialog()
    _detect_media(d)
    d.name_edit.setText("My Custom Name")
    d.name_edit.textEdited.emit("My Custom Name")
    for row in _selectable(d):
        d.quality_list.setCurrentRow(row)
        _pump(2)
        assert d.name_edit.text() == "My Custom Name", d.name_edit.text()
    d.reject()


def test_direct_and_playlist_names_are_not_tagged():
    """Direct downloads have no quality row, so the name must stay plain."""
    d = _dialog()
    _detect_media(d, "Some Video")
    d._on_detected(d._seq, {"type": "direct", "filename": "archive.zip", "size": 10})
    _pump(3)
    d.quality_list.setCurrentRow(_selectable(d)[0])
    _pump(2)
    assert d.name_edit.text() == "archive.zip", d.name_edit.text()
    d.reject()


def test_detected_title_keeps_original_name_without_presets():
    d = _dialog()
    d._on_detected(d._seq, {"type": "media",
                            "info": {"title": "Plain Title", "duration": 5},
                            "presets": []})
    _pump(3)
    assert d.name_edit.text() == "Plain Title", d.name_edit.text()
    d.reject()


if __name__ == "__main__":
    failures = []
    for name, fn in sorted(globals().items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        try:
            fn()
            print(f"  PASS  {name}")
        except Exception as exc:  # noqa: BLE001
            failures.append(name)
            print(f"  FAIL  {name}: {type(exc).__name__}: {exc}")
            if os.environ.get("VERBOSE"):
                traceback.print_exc()
    _window._closing = True
    # Never let a leaked worker keep the process alive at exit.
    for d in _DIALOGS:
        d.pool.waitForDone(5000)
    print("all dialog tests passed" if not failures
          else f"{len(failures)} failed: {', '.join(failures)}")
    sys.exit(1 if failures else 0)
