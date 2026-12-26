"""IDM-style quality picker for the Add URL dialog.

A plain QComboBox cannot show what matters when choosing a stream: two 1080p
variants (60fps H.264 vs 30fps AV1) look identical, and there is nowhere to
show resolution, framerate, codec or size. Real IDM lists every stream with
those details and a size estimate, so this does the same: one row per format,
grouped by kind, painted by a delegate rather than built from item widgets.
"""

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QListWidget,
    QListWidgetItem,
    QStyledItemDelegate,
    QStyle,
    QStyleOptionViewItem,
)

from ui.theme import Fonts, c

# Row kinds, in display order.
KIND_HEADER = "header"
KIND_COMBINED = "combined"
KIND_VIDEO_ONLY = "video_only"
KIND_AUDIO = "audio"

ROW_HEIGHT = 54
HEADER_HEIGHT = 28

# Headers are keyed by group, not by kind: the "video" group holds both
# combined and video-only rows, so labelling it after the first row's kind
# would caption a video-only stream as "Video + audio". Each row's own detail
# line already says "video only".
_GROUP_LABELS = {
    "video": "Video",
    "audio": "Audio only",
}


def _fmt_size(num_bytes):
    from utils.helpers import format_size

    if not num_bytes:
        return "size unknown"
    return format_size(num_bytes)


class _StreamDelegate(QStyledItemDelegate):
    """Paints one stream per row: title + badge on top, details + size below."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.fonts = Fonts()

    def sizeHint(self, option, index):
        kind = index.data(Qt.ItemDataRole.UserRole)
        if kind == KIND_HEADER:
            return QSize(0, HEADER_HEIGHT)
        return QSize(0, ROW_HEIGHT)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index):
        row = index.data(Qt.ItemDataRole.UserRole + 1)
        if not isinstance(row, dict):
            super().paint(painter, option, index)
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

        if row["kind"] == KIND_HEADER:
            self._paint_header(painter, rect, row, selected, hovered)
            painter.restore()
            return

        if selected:
            bg = QColor(c("accent_soft"))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg)
            painter.drawRoundedRect(rect.adjusted(4, 1, -4, -1), 8, 8)
            if c("name") == "light":
                accent_edge = QColor(c("accent"))
                painter.setPen(QPen(accent_edge, 1))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(rect.adjusted(4, 1, -4, -1), 8, 8)
        elif hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(c("hover")))
            painter.drawRoundedRect(rect.adjusted(4, 1, -4, -1), 8, 8)

        left = rect.left() + 14
        right = rect.right() - 14
        # yt-dlp often cannot know a stream's size up front. Showing "0 B"
        # would read as an empty file, so mark it unknown instead.
        raw_size = row.get("filesize") or 0
        size_text = _fmt_size(raw_size) if raw_size else "—"
        fm = QFontMetrics(self.fonts.small())
        size_w = fm.horizontalAdvance(size_text) + 16

        # --- size, right aligned, vertically centred
        painter.setFont(self.fonts.small())
        painter.setPen(QColor(c("text_dim") if not selected else c("text_muted")))
        painter.drawText(
            QRect(right - size_w, rect.top() + 8, size_w, 18),
            int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            size_text,
        )

        # --- title
        title_right = right - size_w - 10
        painter.setFont(self.fonts.small_bold())
        painter.setPen(QColor(c("accent") if selected else c("text")))
        title_w = max(40, title_right - left)
        title_rect = QRect(left, rect.top() + 6, title_w, 20)
        title = fm.elidedText(row["title"], Qt.TextElideMode.ElideRight, title_w)
        painter.drawText(
            title_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            title,
        )

        # --- badge after the title (4K / Full HD / Audio)
        tag = row.get("tag")
        if tag:
            tfm = QFontMetrics(self.fonts.tiny())
            tag_w = tfm.horizontalAdvance(tag) + 12
            tag_x = left + min(title_w, fm.horizontalAdvance(title)) + 8
            if tag_x + tag_w < title_right - 4:
                self._paint_badge(
                    painter, QRect(tag_x, rect.top() + 8, tag_w, 16),
                    tag, row["kind"], selected,
                )

        # --- detail line
        painter.setFont(self.fonts.tiny())
        painter.setPen(QColor(c("text_muted") if selected else c("text_dim")))
        detail_w = max(40, right - left)
        detail = row.get("details", "")
        detail = fm.elidedText(detail, Qt.TextElideMode.ElideRight, detail_w)
        painter.drawText(
            QRect(left, rect.top() + 28, detail_w, 18),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            detail,
        )
        painter.restore()

    def _paint_badge(self, painter, rect, text, kind, selected):
        if kind == KIND_AUDIO:
            fill, text_col = c("info"), "#ffffff"
        elif kind == KIND_VIDEO_ONLY:
            fill, text_col = c("warning"), "#ffffff"
        else:
            fill = c("accent") if selected else c("accent_soft")
            text_col = "#ffffff" if selected else c("accent")
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(fill))
        painter.drawRoundedRect(rect, 8, 8)
        painter.setFont(self.fonts.tiny())
        painter.setPen(QColor(text_col))
        painter.drawText(
            rect, int(Qt.AlignmentFlag.AlignCenter), text
        )

    def _paint_header(self, painter, rect, row, selected, hovered):
        painter.setFont(self.fonts.tiny())
        painter.setPen(QColor(c("text_dim")))
        painter.drawText(
            rect.adjusted(14, 0, -14, 0),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            row["title"],
        )
        line_y = rect.bottom() - 6
        painter.setPen(QPen(QColor(c("border")), 1))
        painter.drawLine(rect.left() + 12, line_y, rect.right() - 12, line_y)



class QualityList(QListWidget):
    """Every stream as its own selectable row, grouped by kind."""

    row_activated = Signal(object)
    rows_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []
        self.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.setUniformItemSizes(False)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(
            QListWidget.ScrollMode.ScrollPerPixel
        )
        self.setFrameShape(QListWidget.Shape.NoFrame)
        self._delegate = _StreamDelegate(self)
        self.setItemDelegate(self._delegate)
        self.setMinimumHeight(268)
        self.itemSelectionChanged.connect(self._on_selection)
        self.itemDoubleClicked.connect(self._on_double_click)

    # -- data ---------------------------------------------------------

    def set_rows(self, rows):
        """Rebuild from build_stream_rows() output, inserting group headers."""
        self._rows = list(rows or [])
        self.blockSignals(True)
        self.clear()
        current = None
        last_group = None
        for row in self._rows:
            if row["group"] != last_group:
                last_group = row["group"]
                header = QListWidgetItem()
                header.setData(Qt.ItemDataRole.UserRole, KIND_HEADER)
                header.setData(
                    Qt.ItemDataRole.UserRole + 1,
                    {"kind": KIND_HEADER,
                     "title": _GROUP_LABELS.get(row["group"], row["group"])},
                )
                header.setFlags(Qt.ItemFlag.NoItemFlags)
                header.setSizeHint(QSize(0, HEADER_HEIGHT))
                self.addItem(header)
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, row["kind"])
            item.setData(Qt.ItemDataRole.UserRole + 1, row)
            item.setSizeHint(QSize(0, ROW_HEIGHT))
            self.addItem(item)
            if current is None and row["kind"] == KIND_COMBINED:
                current = item
        self.blockSignals(False)

        if current is not None:
            self.setCurrentItem(current)
        elif self._rows:
            self.setCurrentRow(self._first_selectable_row())
        self.rows_changed.emit()

    def _first_selectable_row(self):
        for row in range(self.count()):
            item = self.item(row)
            if item.flags() & Qt.ItemFlag.ItemIsSelectable:
                return row
        return 0

    # -- selection ---------------------------------------------------

    def selectable_rows(self):
        """The stream rows only, with the group headers filtered out."""
        return [r for r in self._rows if r.get("kind") != KIND_HEADER]

    def current_row_data(self):
        item = self.currentItem()
        if item is None:
            return None
        row = item.data(Qt.ItemDataRole.UserRole + 1)
        if not isinstance(row, dict) or row.get("kind") == KIND_HEADER:
            return None
        return row

    def select_format(self, spec):
        for row in range(self.count()):
            item = self.item(row)
            data = item.data(Qt.ItemDataRole.UserRole + 1)
            if isinstance(data, dict) and data.get("spec") == spec:
                self.setCurrentRow(row)
                return True
        return False

    def _on_selection(self):
        self.row_activated.emit(self.current_row_data())

    def _on_double_click(self, item):
        data = item.data(Qt.ItemDataRole.UserRole + 1)
        if isinstance(data, dict) and data.get("kind") != KIND_HEADER:
            self.row_activated.emit(data)
