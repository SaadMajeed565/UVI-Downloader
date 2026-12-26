"""Regression tests for HEVC handling and the codec warning.

    python tests/test_hevc.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.media_detector import (  # noqa: E402
    CODEC_ALL,
    CODEC_RECOMMENDED,
    _compat_rank,
    _short_codec,
    build_stream_rows,
    filter_stream_rows,
)


def _fmt(**kw):
    base = {
        "format_id": "x",
        "vcodec": "none",
        "acodec": "none",
        "width": None,
        "height": None,
        "abr": None,
        "filesize": None,
        "ext": "mp4",
    }
    base.update(kw)
    return base


def test_hevc_aliases_collapse_to_one_codec():
    # "h265" was unmapped, so it ranked as an unknown codec below even VP8
    # and lost every recommended-quality comparison.
    names = ["h265", "hevc", "hev1", "hev1.1.6.L120.90", "hvc1.2.4.L153.B0", "x265"]
    for name in names:
        assert _short_codec(name) == "HEVC", (name, _short_codec(name))


def test_hevc_aliases_share_a_compatibility_rank():
    ranks = {_compat_rank(_short_codec(n).lower()) for n in ("h265", "hev1", "hvc1", "x265")}
    assert len(ranks) == 1, ranks
    # It must rank as a real codec, not fall through to the unknown bucket.
    assert ranks.pop() < len(("h.264", "vp9", "av1", "hevc", "vp8", "theora"))


def test_h264_aliases_unchanged():
    for name in ("avc1.640028", "avc3", "h264", "x264"):
        assert _short_codec(name) == "H.264", (name, _short_codec(name))


def test_other_codecs_unchanged():
    cases = {
        "vp09.00.50.08": "VP9",
        "vp9": "VP9",
        "vp8": "VP8",
        "av01.0.08M.08": "AV1",
        "theora": "Theora",
        "mp4a.40.2": "AAC",
        "opus": "Opus",
        "flac": "FLAC",
    }
    for name, expected in cases.items():
        assert _short_codec(name) == expected, (name, _short_codec(name), expected)


def test_blank_and_none_stay_blank():
    for name in ("", "none", None):
        assert _short_codec(name) == ""


def _tiktok_like_formats():
    """A TikTok-style listing: an HEVC-only video plus AAC audio."""
    return {
        "formats": [
            _fmt(format_id="h265", vcodec="h265", height=1280, width=720, ext="mp4"),
            _fmt(format_id="aac", acodec="mp4a.40.2", abr=128),
        ]
    }


def test_hevc_only_video_is_labelled_hevc():
    rows = build_stream_rows(_tiktok_like_formats())
    video = [r for r in rows if r["kind"] != "audio"]
    assert video, rows
    assert video[0]["codec"] == "HEVC", video[0]
    assert video[0]["codec_key"] == "hevc", video[0]


def test_hevc_and_avc_variants_of_one_resolution_are_not_separate_rows():
    """Both are HEVC, so the recommended filter must collapse them."""
    data = {
        "formats": [
            _fmt(format_id="a", vcodec="h265", height=720, width=1280),
            _fmt(format_id="b", vcodec="hev1.1.6", height=720, width=1280),
        ]
    }
    rows = filter_stream_rows(build_stream_rows(data), CODEC_RECOMMENDED)
    videos = [r for r in rows if r["kind"] != "audio"]
    assert len(videos) == 1, videos


def test_recommended_prefers_h264_over_hevc():
    data = {
        "formats": [
            _fmt(format_id="hevc", vcodec="hev1.2.4", height=1080, width=1920),
            _fmt(format_id="avc", vcodec="avc1.640028", height=1080, width=1920),
        ]
    }
    rows = filter_stream_rows(build_stream_rows(data), CODEC_RECOMMENDED)
    videos = [r for r in rows if r["kind"] != "audio"]
    assert len(videos) == 1, videos
    assert videos[0]["codec"] == "H.264", videos[0]


def test_codec_filter_selects_hevc_explicitly():
    data = {
        "formats": [
            _fmt(format_id="hevc", vcodec="h265", height=1080, width=1920),
            _fmt(format_id="avc", vcodec="avc1.640028", height=1080, width=1920),
        ]
    }
    rows = filter_stream_rows(build_stream_rows(data), "HEVC")
    videos = [r for r in rows if r["kind"] != "audio"]
    assert videos and all(r["codec"] == "HEVC" for r in videos), videos


def test_codec_all_keeps_every_variant():
    data = {
        "formats": [
            _fmt(format_id="hevc", vcodec="h265", height=720, width=1280),
            _fmt(format_id="avc", vcodec="avc1.640028", height=720, width=1280),
        ]
    }
    rows = filter_stream_rows(build_stream_rows(data), CODEC_ALL)
    videos = [r for r in rows if r["kind"] != "audio"]
    assert len(videos) == 2, videos


def test_title_whitespace_is_stripped_before_it_reaches_a_filename():
    """A trailing space in a title would otherwise yield 'name .mp4'."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from ui.theme import set_mode, stylesheet

    app = QApplication.instance() or QApplication([])
    set_mode("dark")
    app.setStyleSheet(stylesheet("dark"))

    import ui.app as ui_app_module

    ui_app_module.DEFAULTS["browser_integration"] = False

    from ui.app import MainWindow
    from ui.dialogs import AddUrlDialog

    window = MainWindow()
    dialogs = []
    try:
        d = AddUrlDialog(window, default_dir="/tmp", default_segments=4)
        dialogs.append(d)
        rows = build_stream_rows(
            {
                "formats": [
                    _fmt(format_id="h265", vcodec="h265", height=1280, width=720),
                    _fmt(format_id="aac", acodec="mp4a.40.2", abr=128),
                ]
            }
        )
        d._apply_media({"title": "  badly spaced title  \n", "duration": 12}, rows)
        name = d.name_edit.text()
        # Stripped, then tagged with the auto-selected quality.
        assert name == "badly spaced title [1280p]", repr(name)
        assert name == name.strip(), repr(name)
    finally:
        for d in dialogs:
            d.close()
        window.close()


def test_warning_is_hidden_for_h264_and_shown_for_hevc():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from ui.theme import set_mode, stylesheet

    app = QApplication.instance() or QApplication([])
    set_mode("dark")
    app.setStyleSheet(stylesheet("dark"))

    import ui.app as ui_app_module

    ui_app_module.DEFAULTS["browser_integration"] = False

    from ui.app import MainWindow
    from ui.dialogs import AddUrlDialog

    window = MainWindow()
    dialogs = []
    try:
        d = AddUrlDialog(window, default_dir="/tmp", default_segments=4)
        dialogs.append(d)
        d._apply_media(
            {"title": "clip"},
            build_stream_rows(
                {"formats": [_fmt(format_id="h265", vcodec="h265", height=720, width=1280)]}
            ),
        )
        assert d.codec_warning.isVisibleTo(d) is False or d.codec_warning.text() == ""
        d._update_codec_warning()
        text = d.codec_warning.text()
        assert "HEVC" in text, repr(text)
        assert "H.264" in text, "the warning should say what to switch to"

        # An H.264 selection must clear it again.
        d.quality_list.set_rows(
            build_stream_rows(
                {"formats": [_fmt(format_id="avc", vcodec="avc1.640028", height=720, width=1280)]}
            )
        )
        d._update_quality_summary()
        assert d.codec_warning.text() == "", repr(d.codec_warning.text())
    finally:
        for d in dialogs:
            d.close()
        window.close()


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        try:
            fn()
            print(f"  PASS  {name}")
        except AssertionError as exc:
            failures += 1
            print(f"  FAIL  {name}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"  ERROR {name}: {type(exc).__name__}: {exc}")
    print("all HEVC tests passed" if not failures else f"{failures} failed")
    sys.exit(1 if failures else 0)
