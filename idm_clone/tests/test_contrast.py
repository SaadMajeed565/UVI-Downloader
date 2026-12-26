"""WCAG contrast checks for every text color in both themes.

The requirement is WCAG AA for all text, so every text-bearing token must clear
4.5:1 against each surface it can be painted on. `track` is excluded because it
is a progress-bar fill, never a text background.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ui.theme import DARK, LIGHT

AA_NORMAL = 4.5

TEXT_TOKENS = [
    "text",
    "text_muted",
    "text_dim",
    "accent",
    "success",
    "warning",
    "error",
    "info",
]

BACKGROUNDS = ["bg", "surface", "surface_2", "hover"]


def _channels(hex_color):
    return tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))


def _relative_luminance(hex_color):
    def lin(channel):
        c = channel / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (lin(v) for v in _channels(hex_color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(fg, bg):
    l1 = _relative_luminance(fg)
    l2 = _relative_luminance(bg)
    if l1 < l2:
        l1, l2 = l2, l1
    return (l1 + 0.05) / (l2 + 0.05)


class TestContrast(unittest.TestCase):
    def test_all_text_tokens_meet_aa_on_every_surface(self):
        failures = []
        for name, palette in (("dark", DARK), ("light", LIGHT)):
            for token in TEXT_TOKENS:
                for background in BACKGROUNDS:
                    ratio = contrast(palette[token], palette[background])
                    if ratio < AA_NORMAL:
                        failures.append(
                            f"{name}.{token} on {name}.{background} "
                            f"= {ratio:.2f}:1 (needs {AA_NORMAL})"
                        )
        self.assertEqual(failures, [], "contrast failures:\n" + "\n".join(failures))

    def test_light_accent_states_are_distinguishable(self):
        # hover/press must be visibly different from the resting accent
        self.assertNotEqual(LIGHT["accent"], LIGHT["accent_hover"])
        self.assertNotEqual(LIGHT["accent_hover"], LIGHT["accent_press"])

    def test_palettes_cover_the_same_keys(self):
        self.assertEqual(sorted(DARK), sorted(LIGHT))


if __name__ == "__main__":
    unittest.main()
