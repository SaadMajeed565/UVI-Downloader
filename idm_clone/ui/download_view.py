"""The download list view.

Holds the checked-set and hover state, and routes clicks to the delegate's hit
zones. Selection for batch operations is independent of the view's own
highlight, matching the old UI's checkbox behaviour.
"""

from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import QAbstractItemView, QListView

from ui import icons
from ui.download_list import DownloadDelegate, DownloadListModel, ROW_HEIGHT
from ui.theme import c


class DownloadView(QListView):
    selection_changed = Signal()
    context_requested = Signal(object, QPoint)
    activated_task = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.controller = None

        self._model = DownloadListModel(self)
        self.setModel(self._model)
        self._delegate = DownloadDelegate(self, self)
        self.setItemDelegate(self._delegate)

        self._checked = set()
        self._hover_row = -1

        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setMouseTracking(True)
        self.setFrameShape(QListView.Shape.NoFrame)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSpacing(0)

    # -- model passthrough ---------------------------------------------

    @property
    def model_(self):
        return self._model

    @property
    def delegate_(self):
        return self._delegate

    def task_at(self, pos):
        """Task under a viewport position."""
        idx = self.indexAt(pos)
        return self._model.task_at(idx.row()) if idx.isValid() else None

    def task_at_index(self, idx):
        """Task for a model index.

        Kept separate from task_at() because that one takes a viewport point:
        passing an index to it hands indexAt() a QModelIndex where it wants a
        QPoint, which PySide6 rejects at runtime.
        """
        if idx is None or not idx.isValid():
            return None
        return self._model.task_at(idx.row())

    # -- checked set ---------------------------------------------------

    def is_checked(self, task):
        return id(task) in self._checked

    def checked_tasks(self):
        return [t for t in self._model.all_tasks() if id(t) in self._checked]

    def set_checked(self, task, value):
        tid = id(task)
        if value:
            self._checked.add(tid)
        else:
            self._checked.discard(tid)
        self.selection_changed.emit()
        row = self._row_of(task)
        if row >= 0:
            idx = self._model.index(row, 0)
            self._model.dataChanged.emit(idx, idx, [])
            self.viewport().update(self.visualRect(idx))

    def toggle_checked(self, task):
        self.set_checked(task, id(task) not in self._checked)

    def clear_checked(self):
        if not self._checked:
            return
        self._checked.clear()
        self.selection_changed.emit()
        self.viewport().update()

    def check_all(self):
        for t in self._model.visible_tasks():
            self._checked.add(id(t))
        self.selection_changed.emit()
        self.viewport().update()

    def drop_checked(self, task):
        self._checked.discard(id(task))

    def _row_of(self, task):
        try:
            return self._model.visible_tasks().index(task)
        except ValueError:
            return -1

    # -- hover ---------------------------------------------------------

    def actions_visible(self, task):
        if self._checked:
            return True
        row = self._row_of(task)
        if row < 0:
            return False
        if row == self._hover_row:
            return True
        idx = self._model.index(row, 0)
        return idx.isValid() and self.selectionModel().isSelected(idx)

    def mouseMoveEvent(self, event):
        idx = self.indexAt(event.position().toPoint())
        row = idx.row() if idx.isValid() else -1
        if row != self._hover_row:
            old, self._hover_row = self._hover_row, row
            if old >= 0:
                self._repaint_row(old)
            if row >= 0:
                self._repaint_row(row)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        old, self._hover_row = self._hover_row, -1
        if old >= 0:
            self._repaint_row(old)
        super().leaveEvent(event)

    def _repaint_row(self, row):
        if 0 <= row < self._model.rowCount():
            idx = self._model.index(row, 0)
            self.viewport().update(self.visualRect(idx))

    # -- checkbox painting --------------------------------------------

    def paintEvent(self, event):
        super().paintEvent(event)
        self._paint_checkboxes(event)

    def _paint_checkboxes(self, event):
        rects = self._visible_row_rects(event)
        if not rects:
            return

        painter = QPainter(self.viewport())
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            dpr = painter.device().devicePixelRatio() or 1.0
            side = 15.0
            for rect in rects:
                task = self._model.task_at(self._row_at_y(rect.top()))
                if task is None:
                    continue
                checked = self.is_checked(task)
                x = rect.left() + 13.0
                top = rect.top() + (rect.height() - side) / 2.0
                box = QRectF(x, top, side, side)

                painter.setPen(
                    QPen(QColor(c("accent") if checked else c("border_strong")), 1.4)
                )
                painter.setBrush(
                    QColor(c("accent") if checked else c("surface_2"))
                )
                painter.drawRoundedRect(box, 4.5, 4.5)

                if checked:
                    pm = icons.pixmap("check", "#ffffff", 11, dpr)
                    painter.drawPixmap(
                        int(x + (side - 11) / 2), int(top + (side - 11) / 2), pm
                    )
        finally:
            painter.end()

    def _visible_row_rects(self, event):
        count = self._model.rowCount()
        if not count:
            return []
        area = event.rect()
        first = max(0, area.top() // ROW_HEIGHT)
        last = min(count - 1, area.bottom() // ROW_HEIGHT)
        out = []
        for row in range(first, last + 1):
            out.append(self.visualRect(self._model.index(row, 0)))
        return out

    def _row_at_y(self, y):
        for row in range(self._model.rowCount()):
            idx = self._model.index(row, 0)
            r = self.visualRect(idx)
            if r.top() <= y < r.bottom():
                return row
        return -1

    # -- interaction ---------------------------------------------------

    def mouseDoubleClickEvent(self, event):
        task = self.task_at(event.position().toPoint())
        if task is not None:
            self.activated_task.emit(task)
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event):
        task = self.task_at(event.pos())
        if task is None:
            return
        self.context_requested.emit(task, event.globalPos())

    def keyPressEvent(self, event: QKeyEvent):
        key = event.key()
        task = self.task_at_index(self.currentIndex())
        if task is None and self._model.rowCount():
            task = self._model.task_at(0)

        if key in (Qt.Key.Key_Space, Qt.Key.Key_K) and task is not None:
            if self.controller:
                self.controller.toggle_pause(task)
            return
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and task is not None:
            if self.controller:
                self.controller.cancel_task(task)
            return
        if key == Qt.Key.Key_Escape and self._checked:
            self.clear_checked()
            return
        super().keyPressEvent(event)

    def selectionChanged(self, selected, deselected):
        super().selectionChanged(selected, deselected)
        self.selection_changed.emit()
