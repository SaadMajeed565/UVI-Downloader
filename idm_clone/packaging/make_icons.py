"""Render the in-app icon to the PNG sizes Debian and hicolor expect.

The app mark is drawn in code (ui.tray.app_icon), so there is no source asset.
This reuses that drawing rather than duplicating it as a separate image file.
"""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

from ui.theme import set_mode  # noqa: E402
from ui.tray import app_icon  # noqa: E402

SIZES = (16, 48, 128, 256, 512)


def main():
    out_root = ROOT / "packaging" / "icons"
    app = QApplication(sys.argv[:1])
    set_mode("dark")
    icon = app_icon(512)

    for size in SIZES:
        target = out_root / f"{size}x{size}" / "apps"
        target.mkdir(parents=True, exist_ok=True)
        pixmap = icon.pixmap(size, size)
        if pixmap.isNull():
            raise SystemExit(f"failed to render {size}px icon")
        path = target / "uvi.png"
        if not pixmap.save(str(path), "PNG"):
            raise SystemExit(f"failed to write {path}")
        print(f"  {path.relative_to(ROOT)}")

    app.quit()


if __name__ == "__main__":
    main()
