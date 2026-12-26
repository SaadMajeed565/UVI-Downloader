"""Vector icons drawn with QPainter.

No image assets: every glyph is stroked into a QPixmap at the current device
pixel ratio and cached, so icons stay crisp on fractional-scaled displays and
cost nothing at runtime after the first paint.
"""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

# Icons are authored in this box and scaled to whatever size is asked for.
_BOX = 24.0

_cache = {}


def _pen(p, color, width):
    pen = QPen(QColor(color))
    pen.setWidthF(width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    return pen


# --------------------------------------------------------------------------
# Glyph painters. Each draws inside a 24x24 box, origin top-left.
# --------------------------------------------------------------------------


def _plus(p, col):
    _pen(p, col, 2.0)
    p.drawLine(QPointF(12, 5), QPointF(12, 19))
    p.drawLine(QPointF(5, 12), QPointF(19, 12))


def _play(p, col):
    _pen(p, col, 1.9)
    path = QPainterPath()
    path.moveTo(8, 5.5)
    path.lineTo(19, 12)
    path.lineTo(8, 18.5)
    path.closeSubpath()
    p.drawPath(path)


def _pause(p, col):
    _pen(p, col, 2.6)
    p.drawLine(QPointF(9.5, 5.5), QPointF(9.5, 18.5))
    p.drawLine(QPointF(14.5, 5.5), QPointF(14.5, 18.5))


def _x(p, col):
    _pen(p, col, 2.0)
    p.drawLine(QPointF(6, 6), QPointF(18, 18))
    p.drawLine(QPointF(18, 6), QPointF(6, 18))


def _check(p, col):
    _pen(p, col, 2.1)
    path = QPainterPath()
    path.moveTo(5, 12.5)
    path.lineTo(10, 17.5)
    path.lineTo(19, 7)
    p.drawPath(path)


def _trash(p, col):
    _pen(p, col, 1.8)
    p.drawLine(QPointF(4, 7), QPointF(20, 7))
    p.drawLine(QPointF(9.5, 7), QPointF(9.5, 4.5))
    p.drawLine(QPointF(14.5, 7), QPointF(14.5, 4.5))
    p.drawLine(QPointF(9.5, 4.5), QPointF(14.5, 4.5))
    p.drawRoundedRect(QRectF(6, 7, 12, 13), 2, 2)
    p.drawLine(QPointF(10.2, 10.5), QPointF(10.2, 16.5))
    p.drawLine(QPointF(13.8, 10.5), QPointF(13.8, 16.5))


def _folder(p, col):
    _pen(p, col, 1.8)
    path = QPainterPath()
    path.moveTo(3.5, 7)
    path.lineTo(9, 7)
    path.lineTo(11, 9.5)
    path.lineTo(20.5, 9.5)
    path.lineTo(20.5, 18.5)
    path.lineTo(3.5, 18.5)
    path.closeSubpath()
    p.drawPath(path)


def _file(p, col):
    _pen(p, col, 1.8)
    path = QPainterPath()
    path.moveTo(6, 4)
    path.lineTo(14, 4)
    path.lineTo(18, 8)
    path.lineTo(18, 20)
    path.lineTo(6, 20)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(14, 4), QPointF(14, 8))
    p.drawLine(QPointF(14, 8), QPointF(18, 8))


def _download(p, col):
    _pen(p, col, 1.9)
    p.drawLine(QPointF(12, 3.5), QPointF(12, 15))
    path = QPainterPath()
    path.moveTo(7, 10.5)
    path.lineTo(12, 15.5)
    path.lineTo(17, 10.5)
    p.drawPath(path)
    p.drawLine(QPointF(4.5, 20), QPointF(19.5, 20))


def _upload(p, col):
    _pen(p, col, 1.9)
    p.drawLine(QPointF(12, 20.5), QPointF(12, 9))
    path = QPainterPath()
    path.moveTo(7, 14)
    path.lineTo(12, 9)
    path.lineTo(17, 14)
    p.drawPath(path)
    p.drawLine(QPointF(4.5, 4.5), QPointF(19.5, 4.5))


def _gear(p, col):
    _pen(p, col, 1.7)
    p.drawEllipse(QPointF(12, 12), 3.6, 3.6)
    p.drawEllipse(QPointF(12, 12), 8.4, 8.4)
    import math

    for i in range(8):
        a = math.radians(i * 45)
        p.drawLine(
            QPointF(12 + 8.4 * math.cos(a), 12 + 8.4 * math.sin(a)),
            QPointF(12 + 10.4 * math.cos(a), 12 + 10.4 * math.sin(a)),
        )


def _clock(p, col):
    _pen(p, col, 1.8)
    p.drawEllipse(QPointF(12, 12), 8.6, 8.6)
    p.drawLine(QPointF(12, 7), QPointF(12, 12.4))
    p.drawLine(QPointF(12, 12.4), QPointF(16, 14.6))


def _search(p, col):
    _pen(p, col, 1.9)
    p.drawEllipse(QPointF(10.5, 10.5), 6.4, 6.4)
    p.drawLine(QPointF(15.2, 15.2), QPointF(20, 20))


def _chevron_right(p, col):
    _pen(p, col, 1.9)
    p.drawLine(QPointF(9.5, 5.5), QPointF(16, 12))
    p.drawLine(QPointF(16, 12), QPointF(9.5, 18.5))


def _chevron_down(p, col):
    _pen(p, col, 1.9)
    p.drawLine(QPointF(5.5, 9.5), QPointF(12, 16))
    p.drawLine(QPointF(12, 16), QPointF(18.5, 9.5))


def _sun(p, col):
    import math

    _pen(p, col, 1.8)
    p.drawEllipse(QPointF(12, 12), 4.4, 4.4)
    for i in range(8):
        a = math.radians(i * 45)
        p.drawLine(
            QPointF(12 + 7 * math.cos(a), 12 + 7 * math.sin(a)),
            QPointF(12 + 9.6 * math.cos(a), 12 + 9.6 * math.sin(a)),
        )


def _moon(p, col):
    _pen(p, col, 1.8)
    path = QPainterPath()
    path.moveTo(19, 14.5)
    path.arcTo(QRectF(3.5, 3.5, 17, 17), 60, 280)
    p.drawPath(path)


def _sort(p, col):
    _pen(p, col, 1.8)
    p.drawLine(QPointF(5, 7.5), QPointF(5, 16.5))
    path = QPainterPath()
    path.moveTo(2.2, 9.8)
    path.lineTo(5, 7)
    path.lineTo(7.8, 9.8)
    p.drawPath(path)
    p.drawLine(QPointF(10, 7.5), QPointF(20, 7.5))
    p.drawLine(QPointF(10, 12), QPointF(17, 12))
    p.drawLine(QPointF(10, 16.5), QPointF(14, 16.5))


def _magnet(p, col):
    _pen(p, col, 2.0)
    path = QPainterPath()
    path.moveTo(5.5, 16.5)
    path.lineTo(5.5, 11)
    path.arcTo(QRectF(5.5, 5.5, 13, 13), 180, -180)
    path.lineTo(18.5, 16.5)
    p.drawPath(path)
    p.drawLine(QPointF(5.5, 13.5), QPointF(9.5, 13.5))
    p.drawLine(QPointF(14.5, 13.5), QPointF(18.5, 13.5))


def _film(p, col):
    _pen(p, col, 1.8)
    p.drawRoundedRect(QRectF(3.5, 5.5, 17, 13), 2, 2)
    for y in (9, 12, 15):
        p.drawLine(QPointF(7, y), QPointF(17, y))


def _music(p, col):
    _pen(p, col, 1.9)
    p.drawLine(QPointF(9, 17.5), QPointF(9, 5.5))
    p.drawLine(QPointF(9, 5.5), QPointF(18, 4))
    p.drawLine(QPointF(18, 4), QPointF(18, 15.5))
    p.drawEllipse(QPointF(6.6, 17.8), 2.6, 2.2)
    p.drawEllipse(QPointF(15.6, 15.4), 2.6, 2.2)


def _image(p, col):
    _pen(p, col, 1.8)
    p.drawRoundedRect(QRectF(3.5, 5.5, 17, 13), 2, 2)
    p.drawEllipse(QPointF(9, 10), 1.5, 1.5)
    path = QPainterPath()
    path.moveTo(4.5, 17)
    path.lineTo(10, 12)
    path.lineTo(14, 15.5)
    path.lineTo(16.5, 13.5)
    path.lineTo(19.5, 16)
    p.drawPath(path)


def _doc(p, col):
    _pen(p, col, 1.8)
    path = QPainterPath()
    path.moveTo(6, 3.5)
    path.lineTo(14, 3.5)
    path.lineTo(18, 7.5)
    path.lineTo(18, 20.5)
    path.lineTo(6, 20.5)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(14, 3.5), QPointF(14, 7.5))
    p.drawLine(QPointF(14, 7.5), QPointF(18, 7.5))
    p.drawLine(QPointF(9, 12), QPointF(15, 12))
    p.drawLine(QPointF(9, 15.5), QPointF(15, 15.5))


def _archive(p, col):
    _pen(p, col, 1.8)
    p.drawLine(QPointF(3.5, 7.5), QPointF(3.5, 4.5))
    p.drawLine(QPointF(3.5, 4.5), QPointF(20.5, 4.5))
    p.drawLine(QPointF(20.5, 4.5), QPointF(20.5, 7.5))
    p.drawRoundedRect(QRectF(3.5, 7.5, 17, 12.5), 2, 2)
    p.drawLine(QPointF(10, 12), QPointF(14, 12))


def _program(p, col):
    _pen(p, col, 1.8)
    p.drawEllipse(QPointF(12, 12), 8.4, 8.4)
    p.drawArc(QRectF(7.2, 7.2, 9.6, 9.6), 30 * 16, 120 * 16)
    p.drawArc(QRectF(7.2, 7.2, 9.6, 9.6), 210 * 16, 120 * 16)


def _code(p, col):
    _pen(p, col, 1.9)
    p.drawLine(QPointF(9, 7.5), QPointF(4, 12))
    p.drawLine(QPointF(4, 12), QPointF(9, 16.5))
    p.drawLine(QPointF(15, 7.5), QPointF(20, 12))
    p.drawLine(QPointF(20, 12), QPointF(15, 16.5))


def _link(p, col):
    _pen(p, col, 1.8)
    p.drawArc(QRectF(3.5, 8.5, 10, 7), 90 * 16, 180 * 16)
    p.drawArc(QRectF(10.5, 8.5, 10, 7), 270 * 16, 180 * 16)
    p.drawLine(QPointF(9, 12), QPointF(15, 12))


def _copy(p, col):
    _pen(p, col, 1.7)
    p.drawRoundedRect(QRectF(8.5, 8.5, 11, 11), 2.0, 2.0)
    path = QPainterPath()
    path.moveTo(15.5, 15.5)
    path.lineTo(15.5, 5.5)
    path.lineTo(5.5, 5.5)
    path.lineTo(5.5, 15.5)
    path.lineTo(8.5, 15.5)
    p.drawPath(path)


def _grid(p, col):
    _pen(p, col, 1.7)
    for x in (5, 14):
        for y in (5, 14):
            p.drawRoundedRect(QRectF(x - 3.2, y - 3.2, 6.4, 6.4), 1.4, 1.4)


def _list(p, col):
    _pen(p, col, 1.8)
    for y in (7, 12, 17):
        p.drawEllipse(QPointF(5.5, y), 1.3, 1.3)
        p.drawLine(QPointF(10, y), QPointF(20, y))


def _dot(p, col):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(col))
    p.drawEllipse(QPointF(12, 12), 3.2, 3.2)


def _alert(p, col):
    _pen(p, col, 1.8)
    p.drawLine(QPointF(12, 6.5), QPointF(12, 13.5))
    p.drawEllipse(QPointF(12, 17), 1.1, 1.1)
    p.drawArc(QRectF(3.5, 3.5, 17, 17), 180 * 16, 180 * 16)


_PAINTERS = {
    "plus": _plus,
    "play": _play,
    "pause": _pause,
    "x": _x,
    "check": _check,
    "trash": _trash,
    "folder": _folder,
    "file": _file,
    "download": _download,
    "upload": _upload,
    "gear": _gear,
    "clock": _clock,
    "search": _search,
    "chevron-right": _chevron_right,
    "chevron-down": _chevron_down,
    "sun": _sun,
    "moon": _moon,
    "sort": _sort,
    "magnet": _magnet,
    "film": _film,
    "music": _music,
    "image": _image,
    "doc": _doc,
    "archive": _archive,
    "program": _program,
    "code": _code,
    "link": _link,
    "grid": _grid,
    "list": _list,
    "dot": _dot,
    "alert": _alert,
    "copy": _copy,
}

# Category -> glyph, mirroring core.categorizer.CATEGORIES.
CATEGORY_ICONS = {
    "Documents": "doc",
    "Archives": "archive",
    "Images": "image",
    "Video": "film",
    "Audio": "music",
    "Programs": "program",
    "Torrents": "magnet",
    "Code": "code",
    "Other": "file",
}


def icon(name, color="#e8ecf4", size=18, dpr=1.0):
    """Return a cached QIcon for `name`, stroked in `color`."""
    return QIcon(_render(name, color, size, dpr))


def pixmap(name, color="#e8ecf4", size=18, dpr=1.0):
    """Return a cached QPixmap for `name`, stroked in `color`.

    Prefer this over ``icon(...).pixmap(...)`` when painting. QIcon.pixmap()
    discards the source devicePixelRatio, so asking it for `size` returns a
    `size`-device-pixel image that renders at `size / dpr` logical pixels --
    half size and soft on any HiDPI screen.
    """
    return _render(name, color, size, dpr)


def _render(name, color, size, dpr):
    painter = _PAINTERS.get(name) or _file
    px = max(8, int(round(size * dpr)))
    key = (name, color, px, dpr)
    hit = _cache.get(key)
    if hit is not None:
        return hit

    pm = QPixmap(px, px)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(px / _BOX, px / _BOX)
    painter(p, color)
    p.end()

    _cache[key] = pm
    return pm


def clear_cache():
    _cache.clear()
