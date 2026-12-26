"""System tray.

Uses QSystemTrayIcon rather than the previous pystray + Pillow + dedicated icon
thread, so the tray is a native part of the Qt event loop and needs no extra
dependency.
"""

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ui.theme import c


def app_icon(size=64, color=None):
    """Rounded-square app mark with a download arrow."""
    color = color or c("accent")
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setBrush(QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(0, 0, size, size, size * 0.24, size * 0.24)

    pen = p.pen()
    p.setPen(QColor("#ffffff"))
    pen.setWidthF(size * 0.085)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    cx = size / 2
    p.drawLine(int(cx), int(size * 0.22), int(cx), int(size * 0.60))
    p.drawLine(int(size * 0.33), int(size * 0.45), int(cx), int(size * 0.62))
    p.drawLine(int(size * 0.67), int(size * 0.45), int(cx), int(size * 0.62))
    p.drawLine(int(size * 0.28), int(size * 0.78), int(size * 0.72), int(size * 0.78))
    p.end()
    return QIcon(pm)


class SystemTray(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self._tray = None

        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.available = False
            return
        self.available = True

        self._tray = QSystemTrayIcon(window)
        self._tray.setIcon(app_icon())
        self._tray.setToolTip("UVI — Download Manager")

        menu = QMenu()
        show = QAction("Show UVI", menu)
        show.triggered.connect(self._show)
        menu.addAction(show)

        downloads = QAction("Downloads", menu)
        downloads.triggered.connect(self._show)
        menu.addAction(downloads)

        menu.addSeparator()
        quit_action = QAction("Quit", menu)
        quit_action.triggered.connect(self._quit)
        menu.addAction(quit_action)

        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_activated)
        self._tray.show()

    def _show(self):
        win = self.window
        win.show()
        win.showNormal()
        win.raise_()
        win.activateWindow()

    def _on_activated(self, reason):
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._show()

    def _quit(self):
        win = self.window
        win._closing = True
        try:
            win._tick_timer.stop()
        except Exception:
            pass
        try:
            win._save_state()
        except Exception:
            pass
        for t in win.view.model_.all_tasks():
            try:
                if getattr(t, "status", "") in ("downloading", "connecting", "queued", "resuming"):
                    t.pause()
                    if hasattr(t, "save_state"):
                        t.save_state()
            except Exception:
                pass
        if win.browser is not None:
            try:
                win.browser.stop()
            except Exception:
                pass
        from PySide6.QtWidgets import QApplication

        QApplication.instance().quit()

    def notify(self, title, message):
        if self._tray is not None:
            self._tray.showMessage(title, message, app_icon(), 4000)
