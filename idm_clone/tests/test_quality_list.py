"""Regression tests for the full-stream quality list.

Covers build_stream_rows() grouping/completeness and the dialog's selected
format spec, which is what actually reaches the download engine.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.media_detector import (
    CODEC_ALL,
    CODEC_RECOMMENDED,
    build_stream_rows,
    filter_stream_rows,
    video_codec_choices,
)

try:
    from PySide6.QtCore import Qt
    _ROW_ROLE = Qt.ItemDataRole.UserRole + 1
    HAVE_QT = True
except ImportError:  # pragma: no cover
    HAVE_QT = False


def row_data(item):
    return item.data(_ROW_ROLE)

FORMATS = [
    {"format_id": "401", "ext": "mp4", "vcodec": "av01.0.12M", "acodec": "mp4a.40.2",
     "height": 2160, "width": 3840, "fps": 60, "tbr": 18000, "filesize": 412_000_000},
    {"format_id": "137", "ext": "mp4", "vcodec": "avc1.640028", "acodec": "mp4a.40.2",
     "height": 1080, "width": 1920, "fps": 60, "tbr": 4500, "filesize": 45_200_000},
    {"format_id": "136", "ext": "mp4", "vcodec": "avc1.4d401f", "acodec": "mp4a.40.2",
     "height": 1080, "width": 1920, "fps": 30, "tbr": 2400, "filesize": 24_100_000},
    {"format_id": "22", "ext": "mp4", "vcodec": "avc1.64001F", "acodec": "mp4a.40.2",
     "height": 720, "width": 1280, "fps": 30, "tbr": 1500, "filesize": 28_000_000},
    {"format_id": "18", "ext": "mp4", "vcodec": "avc1.42001E", "acodec": "mp4a.40.2",
     "height": 360, "width": 640, "fps": 30, "tbr": 600, "filesize": 12_000_000},
    {"format_id": "140", "ext": "m4a", "vcodec": "none", "acodec": "mp4a.40.2",
     "abr": 128, "tbr": 128, "filesize": 3_100_000},
    {"format_id": "251", "ext": "webm", "vcodec": "none", "acodec": "opus",
     "abr": 160, "tbr": 160, "filesize": 4_200_000},
]


def rows(formats=None):
    return build_stream_rows({"formats": formats or FORMATS})


def titles(kind=None):
    return [r["title"] for r in rows() if kind is None or r["kind"] == kind]


class TestBuildStreamRows(unittest.TestCase):
    def test_every_distinct_video_stream_is_present(self):
        # 60fps and 30fps at 1080p must not collapse into one row
        self.assertEqual(
            sorted(titles("combined")),
            ["1080p", "1080p", "2160p", "360p", "720p"],
        )

    def test_all_formats_are_accounted_for(self):
        data_rows = [r for r in rows() if r["kind"] != "audio"]
        self.assertEqual(len(data_rows), 5)
        self.assertEqual(len([r for r in rows() if r["kind"] == "audio"]), 2)

    def test_audio_rows_show_bitrate_not_resolution(self):
        audio = [r for r in rows() if r["kind"] == "audio"]
        self.assertEqual([r["title"] for r in audio], ["160 kbps", "128 kbps"])

    def test_rows_are_ordered_best_first(self):
        data_rows = [r for r in rows() if r["kind"] != "audio"]
        self.assertEqual(data_rows[0]["title"], "2160p")
        self.assertEqual(data_rows[0]["spec"], "401")

    def test_group_order_is_video_then_audio(self):
        groups = []
        for r in rows():
            if r["kind"] != "header" and r["group"] not in groups:
                groups.append(r["group"])
        self.assertEqual(groups, ["video", "audio"])

    def test_rows_expose_the_fields_the_delegate_paints(self):
        for r in rows():
            for key in ("kind", "title", "details", "filesize", "spec",
                        "has_video", "has_audio", "height", "fps"):
                self.assertIn(key, r, f"row missing {key}: {r}")

    def test_no_duplicate_specs(self):
        specs = [r["spec"] for r in rows()]
        self.assertEqual(len(specs), len(set(specs)))

    def test_formats_without_dimensions_are_ignored(self):
        noise = [
            {"format_id": "sb0", "ext": "mhtml", "vcodec": "none", "acodec": "none"},
            {"format_id": "sb1", "ext": "mhtml", "vcodec": "none", "acodec": "none"},
        ]
        self.assertEqual(len(rows(noise)), 0)

    def test_video_only_merges_best_audio_when_ffmpeg_available(self):
        video_only = [
            {"format_id": "248", "ext": "webm", "vcodec": "vp9", "acodec": "none",
             "height": 1080, "width": 1920, "fps": 30, "tbr": 2200, "filesize": 22_000_000},
        ]
        out = build_stream_rows({"formats": video_only + FORMATS}, allow_video_only=True)
        vo = [r for r in out if r["kind"] == "video_only"]
        self.assertEqual(len(vo), 1)
        self.assertEqual(vo[0]["spec"], "248+bestaudio")
        # size estimate includes the best audio track
        self.assertGreater(vo[0]["filesize"], 22_000_000)

    def test_video_only_dropped_without_ffmpeg(self):
        video_only = [
            {"format_id": "248", "ext": "webm", "vcodec": "vp9", "acodec": "none",
             "height": 1080, "width": 1920, "fps": 30, "tbr": 2200, "filesize": 22_000_000},
        ]
        out = build_stream_rows({"formats": video_only + FORMATS}, allow_video_only=False)
        self.assertEqual([r for r in out if r["kind"] == "video_only"], [])


MULTI_CODEC = [
    {"format_id": "401", "ext": "mp4", "vcodec": "av01.0.12M", "acodec": "mp4a.40.2",
     "height": 2160, "width": 3840, "fps": 60, "tbr": 18000, "filesize": 412_000_000},
    {"format_id": "315", "ext": "webm", "vcodec": "vp9", "acodec": "opus",
     "height": 2160, "width": 3840, "fps": 30, "tbr": 14000, "filesize": 300_000_000},
    {"format_id": "137", "ext": "mp4", "vcodec": "avc1.640028", "acodec": "mp4a.40.2",
     "height": 1080, "width": 1920, "fps": 60, "tbr": 4500, "filesize": 45_200_000},
    {"format_id": "136", "ext": "mp4", "vcodec": "avc1.4d401f", "acodec": "mp4a.40.2",
     "height": 1080, "width": 1920, "fps": 30, "tbr": 2400, "filesize": 24_100_000},
    {"format_id": "22", "ext": "mp4", "vcodec": "avc1.64001F", "acodec": "mp4a.40.2",
     "height": 720, "width": 1280, "fps": 30, "tbr": 1500, "filesize": 28_000_000},
    {"format_id": "140", "ext": "m4a", "vcodec": "none", "acodec": "mp4a.40.2",
     "abr": 128, "tbr": 128, "filesize": 3_100_000},
    {"format_id": "251", "ext": "webm", "vcodec": "none", "acodec": "opus",
     "abr": 160, "tbr": 160, "filesize": 4_200_000},
]


def multi_rows():
    return build_stream_rows({"formats": MULTI_CODEC}, allow_video_only=True)


def heights(out):
    return [r["height"] for r in out if r["kind"] != "audio"]


def header_count(out):
    return len({r["group"] for r in out})


def codecs_in(out):
    return [r["codec"] for r in out if r["kind"] != "audio"]


class TestCodecFilter(unittest.TestCase):
    def setUp(self):
        self.rows = multi_rows()

    def test_choices_come_from_the_video_actually_present(self):
        self.assertEqual(video_codec_choices(self.rows), ["h.264", "vp9", "av1"])

    def test_choices_ignore_audio_codecs(self):
        keys = video_codec_choices(self.rows)
        self.assertNotIn("opus", keys)
        self.assertNotIn("aac", keys)

    def test_all_codecs_returns_everything_unchanged(self):
        self.assertEqual(filter_stream_rows(self.rows, CODEC_ALL), self.rows)

    def test_recommended_has_exactly_one_row_per_resolution(self):
        out = filter_stream_rows(self.rows, CODEC_RECOMMENDED)
        self.assertEqual(heights(out), sorted(set(heights(out)), reverse=True))
        self.assertEqual(len(heights(out)), len(set(heights(out))))

    def test_recommended_prefers_the_widest_supported_codec(self):
        out = filter_stream_rows(self.rows, CODEC_RECOMMENDED)
        # H.264 is offered at 1080p, so it must win over the VP9/AV1 options
        at_1080 = [r for r in out if r["height"] == 1080]
        self.assertEqual([r["codec"] for r in at_1080], ["H.264"])
        # and at 2160p, where only VP9/AV1 exist, VP9 wins
        at_2160 = [r for r in out if r["height"] == 2160]
        self.assertEqual([r["codec"] for r in at_2160], ["VP9"])

    def test_recommended_keeps_the_best_frame_rate(self):
        out = filter_stream_rows(self.rows, CODEC_RECOMMENDED)
        at_1080 = [r for r in out if r["height"] == 1080][0]
        self.assertEqual(at_1080["fps"], 60)
        self.assertEqual(at_1080["spec"], "137")

    def test_specific_codec_keeps_every_variant(self):
        out = filter_stream_rows(self.rows, "h.264")
        at_1080 = [r["fps"] for r in out if r["height"] == 1080]
        self.assertEqual(sorted(at_1080), [30, 60])

    def test_specific_codec_excludes_other_codecs(self):
        for codec in ("h.264", "vp9", "av1"):
            out = filter_stream_rows(self.rows, codec)
            for row in out:
                if row["kind"] != "audio":
                    self.assertEqual(row["codec_key"], codec)

    def test_audio_survives_every_filter(self):
        for codec in (CODEC_RECOMMENDED, CODEC_ALL, "h.264", "vp9", "av1"):
            out = filter_stream_rows(self.rows, codec)
            audio = [r for r in out if r["kind"] == "audio"]
            self.assertEqual(len(audio), 2, f"audio lost for {codec}")

    def test_audio_rows_name_their_own_codec(self):
        audio = {r["format_id"]: r["codec"] for r in self.rows if r["kind"] == "audio"}
        self.assertEqual(audio, {"251": "Opus", "140": "AAC"})

    def test_filter_preserves_original_ordering(self):
        order = {id(r): i for i, r in enumerate(self.rows)}
        for codec in (CODEC_RECOMMENDED, CODEC_ALL, "h.264"):
            out = filter_stream_rows(self.rows, codec)
            self.assertEqual(
                [order[id(r)] for r in out], sorted(order[id(r)] for r in out)
            )

    def test_unknown_codec_yields_only_audio(self):
        out = filter_stream_rows(self.rows, "theora")
        self.assertEqual([r["kind"] for r in out], ["audio", "audio"])

    def test_empty_input_is_safe(self):
        self.assertEqual(filter_stream_rows([], CODEC_RECOMMENDED), [])
        self.assertEqual(filter_stream_rows(None, CODEC_ALL), [])
        self.assertEqual(video_codec_choices(None), [])

    def test_rows_carry_machine_readable_codec(self):
        for row in self.rows:
            self.assertIn("codec", row)
            self.assertIn("codec_key", row)


class TestCodecCombo(unittest.TestCase):
    def setUp(self):
        if not HAVE_QT:
            self.skipTest("PySide6 unavailable")
        from PySide6.QtWidgets import QApplication

        self.app = QApplication.instance() or QApplication([])

    def _dialog(self, rows):
        from ui.dialogs import AddUrlDialog

        d = AddUrlDialog(None, default_dir="/tmp", default_segments=4)
        d._set_presets(rows)
        return d

    def test_default_is_recommended(self):
        d = self._dialog(multi_rows())
        self.assertEqual(d.codec_combo.currentData(), CODEC_RECOMMENDED)

    def test_combo_lists_recommended_all_then_each_codec(self):
        d = self._dialog(multi_rows())
        self.assertEqual(
            [d.codec_combo.itemData(i) for i in range(d.codec_combo.count())],
            [CODEC_RECOMMENDED, CODEC_ALL, "h.264", "vp9", "av1"],
        )

    def test_switching_combo_refilters_the_list(self):
        d = self._dialog(multi_rows())
        recommended = {r["spec"] for r in d.quality_list.selectable_rows()}
        d.codec_combo.setCurrentIndex(d.codec_combo.findData("h.264"))
        h264 = {r["spec"] for r in d.quality_list.selectable_rows()}
        expected = filter_stream_rows(multi_rows(), "h.264")
        self.assertEqual(
            d.quality_list.count(), len(expected) + header_count(expected)
        )
        # Recommended drops the 2160p AV1/VP9 rows; H.264 keeps both 1080p
        # variants but has nothing at 2160p.
        self.assertNotIn("401", recommended)
        self.assertEqual(h264 & {"137", "136", "22"}, {"137", "136", "22"})

    def test_selected_row_survives_a_filter_change(self):
        d = self._dialog(multi_rows())
        # select the 720p row under Recommended, then switch to H.264
        for i in range(d.quality_list.count()):
            data = row_data(d.quality_list.item(i))
            if data and data["title"] == "720p":
                d.quality_list.setCurrentRow(i)
                break
        d.codec_combo.setCurrentIndex(d.codec_combo.findData("h.264"))
        sel = d.quality_list.current_row_data()
        self.assertIsNotNone(sel)
        self.assertEqual(d._quality_spec(), {"format_spec": sel["spec"]})

    def test_summary_reports_filtered_counts(self):
        d = self._dialog(multi_rows())
        self.assertIn("best", d.quality_summary.text())
        d.codec_combo.setCurrentIndex(d.codec_combo.findData("av1"))
        self.assertIn("audio", d.quality_summary.text())

    def test_combo_disabled_when_no_video_formats(self):
        d = self._dialog([])
        self.assertFalse(d.codec_combo.isEnabled())


class TestMalformedFormats(unittest.TestCase):
    """yt-dlp output is not always tidy; none of this may raise."""

    def _rows(self, formats, **kw):
        return build_stream_rows({"formats": formats}, **kw)

    def test_numeric_strings_do_not_crash(self):
        rows = self._rows([{
            "format_id": "1", "ext": "mp4", "vcodec": "avc1", "acodec": "mp4a",
            "height": "1080", "width": "1920", "fps": "60", "tbr": "4000",
            "filesize": "5000",
        }])
        self.assertEqual([r["title"] for r in rows], ["1080p"])
        self.assertEqual(rows[0]["height"], 1080)

    def test_scientific_notation_filesize(self):
        rows = self._rows([{
            "format_id": "1", "ext": "mp4", "vcodec": "avc1", "acodec": "mp4a",
            "height": 1080, "width": 1920, "fps": 60, "tbr": 1,
            "filesize": "1e6",
        }])
        self.assertEqual(rows[0]["filesize"], 1000000)

    def test_labels_never_show_a_decimal_height(self):
        rows = self._rows([{
            "format_id": "1", "ext": "mp4", "vcodec": "avc1", "acodec": "mp4a",
            "height": 1080.0, "width": 1920.0, "fps": 59.94, "tbr": 4000,
            "filesize": 1000,
        }])
        self.assertEqual(rows[0]["title"], "1080p")
        self.assertEqual(rows[0]["details"].split("  \u00b7  ")[0], "1920x1080")
        # fractional fps is rounded for display
        self.assertIn("60 fps", rows[0]["details"])

    def test_unparseable_numbers_degrade_to_zero(self):
        rows = self._rows([{
            "format_id": "1", "ext": "mp4", "vcodec": "avc1", "acodec": "mp4a",
            "height": "abc", "width": None, "fps": "NaN", "tbr": "inf",
            "filesize": "xyz",
        }])
        self.assertEqual(rows, [])

    def test_negative_numbers_are_clamped(self):
        rows = self._rows([{
            "format_id": "1", "ext": "mp4", "vcodec": "avc1", "acodec": "mp4a",
            "height": -1080, "width": -1920, "fps": -60, "tbr": -5,
            "filesize": -1,
        }])
        self.assertEqual(rows, [])

    def test_null_codecs_are_not_treated_as_present(self):
        rows = self._rows([{
            "format_id": "1", "ext": "mp4", "vcodec": None, "acodec": None,
            "height": 1080, "width": 1920,
        }])
        self.assertEqual(rows, [], "None codecs must not look like video+audio")

    def test_blank_codecs_are_not_treated_as_present(self):
        rows = self._rows([{
            "format_id": "1", "ext": "mp4", "vcodec": "", "acodec": "   ",
            "height": 1080, "width": 1920,
        }])
        self.assertEqual(rows, [])

    def test_video_codec_without_dimensions_is_dropped_not_called_audio(self):
        rows = self._rows([{
            "format_id": "1", "ext": "mp4", "vcodec": "avc1", "acodec": "none",
            "height": 0, "width": 0, "filesize": 100,
        }])
        self.assertEqual(rows, [], "artwork must not be listed as an audio track")

    def test_genuine_audio_survives_the_dimension_filter(self):
        rows = self._rows([{
            "format_id": "140", "ext": "m4a", "vcodec": "none",
            "acodec": "mp4a.40.2", "abr": 128, "tbr": 128, "filesize": 3100000,
        }])
        self.assertEqual([r["kind"] for r in rows], ["audio"])


class TestGroupHeaders(unittest.TestCase):
    def setUp(self):
        if not HAVE_QT:
            self.skipTest("PySide6 unavailable")
        from PySide6.QtWidgets import QApplication

        self.app = QApplication.instance() or QApplication([])

    def _headers(self, dialog):
        out = []
        for row in range(dialog.quality_list.count()):
            item = dialog.quality_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == "header":
                out.append(row_data(item)["title"])
        return out

    def test_video_only_row_is_not_captioned_video_plus_audio(self):
        from ui.dialogs import AddUrlDialog

        formats = [
            {"format_id": "137", "ext": "mp4", "vcodec": "avc1", "acodec": "mp4a",
             "height": 1080, "width": 1920, "fps": 60, "tbr": 4500,
             "filesize": 45_200_000},
            {"format_id": "248", "ext": "webm", "vcodec": "vp9", "acodec": "none",
             "height": 720, "width": 1280, "fps": 30, "tbr": 2200,
             "filesize": 22_000_000},
        ]
        rows = build_stream_rows({"formats": formats}, allow_video_only=True)
        kinds = {r["kind"] for r in rows}
        self.assertIn("video_only", kinds, "test needs a video-only row")

        d = AddUrlDialog(None, default_dir="/tmp", default_segments=4)
        d.codec_combo.setCurrentIndex(d.codec_combo.findData(CODEC_ALL))
        d._set_presets(rows)
        headers = self._headers(d)
        self.assertIn("Video", headers)
        for bad in ("Video + audio", "Video only  (merged with best audio)"):
            self.assertNotIn(bad, headers)


class TestQualityListSpec(unittest.TestCase):
    """The list replaces the combo, so the chosen spec must still be exact."""

    def setUp(self):
        if not HAVE_QT:
            self.skipTest("PySide6 unavailable")
        from PySide6.QtWidgets import QApplication

        self.app = QApplication.instance() or QApplication([])

    def _dialog(self):
        from ui.dialogs import AddUrlDialog

        dialog = AddUrlDialog(None, default_dir="/tmp", default_segments=4)
        dialog._set_presets(rows())
        return dialog

    def test_list_exposes_one_row_per_stream(self):
        dialog = self._dialog()
        # the dialog defaults to the deduping Recommended filter
        dialog.codec_combo.setCurrentIndex(dialog.codec_combo.findData(CODEC_ALL))
        data = rows()
        self.assertEqual(
            dialog.quality_list.count(), len(data) + header_count(data),
            "one item per stream plus one header per group",
        )
        self.assertEqual(dialog.quality_list.current_row_data()["spec"], "401")

    def test_default_spec_matches_the_selected_row(self):
        dialog = self._dialog()
        self.assertEqual(dialog._quality_spec(), {"format_spec": "401"})

    def test_selecting_an_audio_row_uses_that_stream(self):
        dialog = self._dialog()
        for i in range(dialog.quality_list.count()):
            data = row_data(dialog.quality_list.item(i))
            if data and data.get("kind") == "audio":
                dialog.quality_list.setCurrentRow(i)
                break
        self.assertEqual(dialog._quality_spec(), {"format_spec": "251"})

    def test_spec_never_appends_bestaudio_twice(self):
        video_only = [
            {"format_id": "248", "ext": "webm", "vcodec": "vp9", "acodec": "none",
             "height": 1080, "width": 1920, "fps": 30, "tbr": 2200, "filesize": 22_000_000},
        ]
        out = build_stream_rows({"formats": video_only + FORMATS}, allow_video_only=True)
        dialog = self._dialog()
        dialog._set_presets(out)
        for i in range(dialog.quality_list.count()):
            data = row_data(dialog.quality_list.item(i))
            if data and data.get("kind") == "video_only":
                dialog.quality_list.setCurrentRow(i)
                spec = dialog._quality_spec()["format_spec"]
                self.assertEqual(spec, "248+bestaudio")
                self.assertNotIn("bestaudio+bestaudio", spec)
                break

    def test_legacy_preset_tuples_still_work(self):
        dialog = self._dialog()
        dialog._set_presets([
            ("Best available", "bestvideo+bestaudio/best", {"filesize": 10}),
            ("1080p", "137", {"has_video": True, "has_audio": True, "height": 1080}),
        ])
        # legacy rows have no codec, so only "Recommended"/"All" are offered
        self.assertEqual(
            [dialog.codec_combo.itemData(i) for i in range(dialog.codec_combo.count())],
            [CODEC_RECOMMENDED, CODEC_ALL],
        )
        dialog.codec_combo.setCurrentIndex(dialog.codec_combo.findData(CODEC_ALL))
        self.assertEqual(dialog.quality_list.count(), 3)  # 1 header + 2 presets
        self.assertEqual(dialog._quality_spec(), {"format_spec": "bestvideo+bestaudio/best"})


if __name__ == "__main__":
    unittest.main()
