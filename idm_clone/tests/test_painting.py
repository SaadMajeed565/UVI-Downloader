"""Download-row painting regressions.

Two classes of bug are pinned here:
  * an icon name with no painter silently renders as a generic file glyph,
  * QIcon.pixmap() throws away the source devicePixelRatio, so on HiDPI
    screens every painted icon comes out at half size and soft.
Plus the right-hand metric columns, which used to share a right edge and
overlap by 56px.
"""

import os
import re
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QApplication

from ui import download_list as dl
from ui import icons
from ui.theme import Fonts, set_mode, stylesheet

_APP = QApplication.instance() or QApplication([])
set_mode("dark")
_APP.setStyleSheet(stylesheet("dark"))

UI_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ui")


def _sources():
    for name in sorted(os.listdir(UI_DIR)):
        if name.endswith(".py"):
            with open(os.path.join(UI_DIR, name), encoding="utf-8") as fh:
                yield name, fh.read()


class TestIconNames(unittest.TestCase):
    def test_every_literal_icon_name_has_a_painter(self):
        """An unknown name falls back to a file glyph instead of failing."""
        pattern = re.compile(r"""icons\.icon\(\s*["']([A-Za-z0-9_-]+)["']""")
        missing = {}
        for name, src in _sources():
            for icon_name in pattern.findall(src):
                if icon_name not in icons._PAINTERS:
                    missing.setdefault(icon_name, []).append(name)
        self.assertEqual(missing, {}, f"icons with no painter: {missing}")

    def test_row_action_glyphs_all_exist(self):
        for action in dl.ACTIONS:
            glyph = dl.ACTION_ICONS.get(action, action)
            self.assertIn(glyph, icons._PAINTERS, f"{action} -> {glyph}")

    def test_action_hit_zones_and_glyphs_agree(self):
        self.assertEqual(set(dl.ACTIONS), set(dl.ACTION_ICONS))

    def test_action_order_is_declared_once(self):
        """Both the hit test and the painter index ACTIONS, so the tuple must
        not be duplicated inline where the two could drift apart."""
        with open(os.path.join(UI_DIR, "download_list.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertEqual(
            src.count('("open", "folder", "cancel", "pause")'), 1,
            "action order is duplicated; use the ACTIONS constant instead",
        )

    def test_unknown_name_falls_back_rather_than_raising(self):
        self.assertFalse(icons.pixmap("no-such-icon", "#fff", 16, 1).isNull())


class TestIconHiDPI(unittest.TestCase):
    def test_pixmap_keeps_logical_size_at_every_dpr(self):
        for dpr in (1.0, 1.5, 2.0, 3.0):
            pm = icons.pixmap("film", "#4c8dff", 19, dpr)
            self.assertFalse(pm.isNull())
            self.assertEqual(pm.devicePixelRatio(), dpr)
            self.assertAlmostEqual(pm.width() / dpr, 19, delta=0.6)

    def test_pixmap_has_enough_device_pixels_to_be_sharp(self):
        """The whole point: a 19px icon at dpr 2 needs ~38 device pixels."""
        pm = icons.pixmap("film", "#4c8dff", 19, 2.0)
        self.assertGreaterEqual(pm.width(), 38)

    def test_qicon_roundtrip_is_what_caused_the_blur(self):
        """Guard the reason icons.pixmap() exists.

        QIcon.pixmap(n, n) returns an n-device-pixel image with dpr forced to
        1, so it draws at n/dpr logical pixels. Callers must not use it.
        """
        icon = icons.icon("film", "#4c8dff", 19, 2.0)
        via_icon = icon.pixmap(19, 19)
        direct = icons.pixmap("film", "#4c8dff", 19, 2.0)
        self.assertLess(via_icon.width(), direct.width())

    def test_cache_distinguishes_dpr(self):
        a = icons.pixmap("play", "#fff", 16, 1.0)
        b = icons.pixmap("play", "#fff", 16, 2.0)
        self.assertIsNot(a, b)
        self.assertEqual(a.width(), 16)
        self.assertEqual(b.width(), 32)

    def test_cache_returns_the_same_object(self):
        self.assertIs(icons.pixmap("pause", "#fff", 18, 1.0),
                      icons.pixmap("pause", "#fff", 18, 1.0))

    def test_no_painted_call_site_goes_through_qicon(self):
        """Painting must use icons.pixmap so the DPR survives."""
        offenders = []
        pattern = re.compile(r"icons\.icon\([^)]*\)\.pixmap\(")
        for name, src in _sources():
            if pattern.search(src):
                offenders.append(name)
        self.assertEqual(offenders, [], f"QIcon round-trip in: {offenders}")


class TestMetricColumns(unittest.TestCase):
    def test_columns_do_not_share_a_right_edge(self):
        right = 880 - dl.PAD
        pct_x = right - dl.PCT_W
        speed_x = pct_x - dl.PCT_GAP - dl.METRIC_W
        speed_right = speed_x + dl.METRIC_W
        self.assertLessEqual(speed_right, pct_x,
                             "speed/eta column overlaps the percentage")

    def test_columns_fit_the_row(self):
        right = 880 - dl.PAD
        self.assertGreaterEqual(right - dl.PCT_W - dl.PCT_GAP - dl.METRIC_W, 0)

    def test_common_speeds_fit_without_eliding(self):
        fm = QFontMetrics(Fonts().num())
        from utils.helpers import format_speed

        for bps in (999, 45000, 1234567, 8345678, 104857600):
            self.assertLessEqual(
                fm.horizontalAdvance(format_speed(bps)), dl.METRIC_W,
                f"{format_speed(bps)} is elided",
            )

    def test_torrent_pair_fits_without_eliding(self):
        fm = QFontMetrics(Fonts().num())
        from utils.helpers import format_speed_compact

        for dl_bps, up_bps in ((45000, 0), (2500000, 180000), (8345678, 1200000)):
            text = f"↓{format_speed_compact(dl_bps)} ↑{format_speed_compact(up_bps)}"
            self.assertLessEqual(fm.horizontalAdvance(text), dl.METRIC_W, text)

    def test_compact_speed_picks_a_sane_unit(self):
        from utils.helpers import format_speed_compact

        self.assertEqual(format_speed_compact(0), "0")
        self.assertEqual(format_speed_compact(999), "999B")
        self.assertTrue(format_speed_compact(45000).endswith("K"))
        self.assertTrue(format_speed_compact(2500000).endswith("M"))
        # 43.95 KB/s must not collapse to "0M"
        self.assertNotEqual(format_speed_compact(45000), "0M")

    def test_eta_fits(self):
        fm = QFontMetrics(Fonts().tiny())
        from utils.helpers import format_eta

        for secs in (0, 59, 312, 7200, 90000, 400000):
            self.assertLessEqual(fm.horizontalAdvance(format_eta(secs)), dl.METRIC_W)

    def test_percent_fits(self):
        fm = QFontMetrics(Fonts().num())
        for pct in (0, 5, 50, 100):
            self.assertLessEqual(fm.horizontalAdvance(f"{pct}%"), dl.PCT_W)


if __name__ == "__main__":
    unittest.main()
