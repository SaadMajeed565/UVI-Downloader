"""Live speed sparkline for the status bar.

The old UI redrew a 100x20 Tk Canvas with delete("all") + create_polygon on
every status event. This paints from a rolling sample buffer instead, and the
window only calls `push()` four times a second.
"""

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import QWidget

from ui.theme import c


class Sparkline(QWidget):
    def __init__(self, parent=None, samples=90, width=92, height=26):
        super().__init__(parent)
        self._values = []
        self._max_samples = samples
        self.setFixedSize(width, height)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def push(self, value):
        self._values.append(float(value or 0))
        if len(self._values) > self._max_samples:
            self._values.pop(0)
        self.update()

    def clear(self):
        self._values.clear()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        if len(self._values) < 2:
            p.setPen(QColor(c("text_dim")))
            p.drawLine(QPointF(0, h - 1), QPointF(w, h - 1))
            p.end()
            return

        top = max(self._values)
        floor = max(top * 0.06, 1.0)
        n = len(self._values)
        step = w / self._max_samples

        pts = []
        for i, v in enumerate(self._values):
            x = w - (n - 1 - i) * step
            norm = (v - floor) / max(top - floor, 1e-6)
            y = h - 2 - max(0.0, min(1.0, norm)) * (h - 5)
            pts.append(QPointF(x, y))

        line = QPainterPath()
        line.moveTo(pts[0])
        for pt in pts[1:]:
            line.lineTo(pt)

        area = QPainterPath(line)
        area.lineTo(pts[-1].x(), h)
        area.lineTo(pts[0].x(), h)
        area.closeSubpath()

        fill = QColor(c("accent"))
        fill.setAlpha(38)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawPath(area)

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QColor(c("accent")))
        p.drawPath(line)
        p.end()
