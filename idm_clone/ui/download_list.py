"""Download list: a QAbstractListModel plus a painting delegate.

The pre-rewrite list kept a CTk frame per row (up to 400 of them) and re-ran
`row._update()` -- roughly 14 widget writes -- on every engine progress tick.
Here a row is *painted*, not instantiated, so the widget count is constant no
matter how many downloads are queued.

The model only re-filters and re-sorts when the query, category, sort key or
task list actually changes. Progress ticks go through `touch()`, which is a
single dataChanged emit per affected row.
"""

from PySide6.QtCore import (
    QAbstractListModel,
    QEvent,
    QModelIndex,
    QRect,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QStyledItemDelegate, QStyle

from ui import icons
from ui.theme import c, Fonts

ROW_HEIGHT = 68
THUMB = 40
PAD = 12

# Right-hand metric columns, laid out right to left. Speed/eta and percent
# used to share the same right edge, so every speed string overlapped the
# percentage and long torrent strings spilled into the filename.
PCT_W = 52
PCT_GAP = 10
METRIC_W = 118

# Hover action names -> icon glyph names. "open" and "cancel" have no painter
# of their own, and an unknown name silently falls back to a generic file.
ACTION_ICONS = {
    "open": "link",
    "folder": "folder",
    "cancel": "x",
    "pause": "pause",
}
ACTIONS = ("open", "folder", "cancel", "pause")

STATUS_TEXT = {
    "idle": "Waiting",
    "connecting": "Connecting…",
    "queued": "In queue",
    "downloading": "Downloading",
    "paused": "Paused",
    "merging": "Merging…",
    "completed": "Completed",
    "error": "Error",
    "cancelled": "Cancelled",
    "resuming": "Resuming…",
}

ACTIVE_STATES = ("downloading", "connecting", "queued", "resuming")

SORT_KEYS = ("default", "name", "size", "progress", "speed", "eta", "status")


def status_color(task):
    s = task.status
    if s in ("downloading", "merging", "resuming"):
        return c("accent")
    if s == "completed":
        return c("success")
    if s == "paused":
        return c("warning")
    if s == "error":
        return c("error")
    if s in ("connecting",):
        return c("info")
    return c("text_dim")


class DownloadListModel(QAbstractListModel):
    order_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tasks = []
        self._visible = []
        self._row_index = {}
        self._categories = {}
        self._query = ""
        self._filter = "all"
        self._category = None
        self._sort = "default"
        self._ascending = True
        self._needs_resort = True
        self._fonts = Fonts()

    # -- Qt plumbing ---------------------------------------------------

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._visible)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self._visible):
            return None
        if role == Qt.ItemDataRole.UserRole:
            return self._visible[index.row()]
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return (
            Qt.ItemFlag.ItemIsEnabled
            | Qt.ItemFlag.ItemIsSelectable
            | Qt.ItemFlag.ItemIsUserCheckable
        )

    def task_at(self, row):
        if 0 <= row < len(self._visible):
            return self._visible[row]
        return None

    def visible_tasks(self):
        return list(self._visible)

    def all_tasks(self):
        return list(self._tasks)

    # -- mutation ------------------------------------------------------

    def add_task(self, task, index=None):
        # We always rebuild the visible list straight after, so there is no point
        # juggling Qt's incremental insert protocol (and no sorting mid-insert,
        # which would shift rows without emitting anything).
        if index is None:
            self._tasks.append(task)
        else:
            self._tasks.insert(max(0, min(index, len(self._tasks))), task)
        self._needs_resort = True
        self.rebuild()

    def remove_task(self, task):
        try:
            self._tasks.remove(task)
        except ValueError:
            return
        self._needs_resort = True
        self.rebuild()

    def clear_all(self):
        self.beginResetModel()
        self._tasks.clear()
        self._visible.clear()
        self._needs_resort = True
        self.endResetModel()

    def set_query(self, text):
        text = (text or "").strip().lower()
        if text == self._query:
            return
        self._query = text
        self._needs_resort = True
        self.rebuild()

    def set_filter(self, mode):
        if mode == self._filter:
            return
        self._filter = mode
        self._needs_resort = True
        self.rebuild()

    def set_category(self, category):
        if category == self._category:
            return
        self._category = category
        self._needs_resort = True
        self.rebuild()

    def set_sort(self, key, ascending=None):
        if key not in SORT_KEYS:
            return
        self._sort = key
        if ascending is not None:
            self._ascending = ascending
        elif self._sort == key and ascending is None:
            pass
        self._needs_resort = True
        self.rebuild()

    def toggle_sort(self, key):
        if self._sort == key:
            self._ascending = not self._ascending
        else:
            self._sort = key
            self._ascending = True
        self._needs_resort = True
        self.rebuild()

    # -- progress ticks ------------------------------------------------

    def touch(self, tasks):
        """Cheap path: repaint the given tasks without re-filtering."""
        if self._needs_resort:
            self.rebuild()
            return
        if self._sort != "default":
            # A sorted list can change rank as values move, so fall back to a
            # rebuild; the common queue-order case stays on the fast path.
            self._needs_resort = True
            self.rebuild()
            return

        rows = sorted(
            r for r in (self._row_index.get(id(t)) for t in tasks) if r is not None
        )
        if not rows:
            return

        # One dataChanged per contiguous run instead of one per task.
        start = prev = rows[0]
        for r in rows[1:] + [None]:
            if r is not None and r == prev + 1:
                prev = r
                continue
            self.dataChanged.emit(self.index(start, 0), self.index(prev, 0), [])
            if r is None:
                break
            start = prev = r

    # -- filtering / sorting -------------------------------------------

    def _passes(self, task):
        if task.status == "cancelled":
            return False
        f = self._filter
        if f == "active" and task.status not in ACTIVE_STATES:
            return False
        if f == "completed" and task.status != "completed":
            return False
        if f == "failed" and task.status != "error":
            return False
        if self._category and self._category_cached(task) != self._category:
            return False
        if self._query and self._query not in (task.filename or "").lower():
            return False
        return True

    def _category_cached(self, task):
        """`to_dict()` builds a fresh dict per call, so memoise per task id."""
        tid = id(task)
        cat = self._categories.get(tid)
        if cat is None:
            cat = self._category_for(task)
            self._categories[tid] = cat
        return cat

    @staticmethod
    def _category_for(task):
        if task.to_dict().get("_torrent"):
            return "Torrents"
        from core.categorizer import categorize

        return categorize(task.filename or "")

    def _sort_key(self, task):
        k = self._sort
        if k == "name":
            return (task.filename or "").lower()
        if k == "size":
            return task.total_size or 0
        if k == "progress":
            return task.progress or 0.0
        if k == "speed":
            return task.speed or 0.0
        if k == "eta":
            return task.eta if task.eta is not None and task.eta >= 0 else float("inf")
        if k == "status":
            order = {
                "downloading": 0, "connecting": 1, "resuming": 2, "merging": 3,
                "paused": 4, "queued": 5, "idle": 6, "error": 7, "completed": 8,
            }
            return order.get(task.status, 9)
        return None

    def rebuild(self):
        if not self._needs_resort:
            return
        self._needs_resort = False
        self.beginResetModel()
        visible = [t for t in self._tasks if self._passes(t)]
        if self._sort != "default":
            visible.sort(key=self._sort_key, reverse=not self._ascending)
        self._visible = visible
        self._row_index = {id(t): i for i, t in enumerate(visible)}
        self.endResetModel()
        self.order_changed.emit()

    def invalidate(self):
        self._needs_resort = True
        self.rebuild()

    def counts(self):
        out = {"all": 0, "active": 0, "completed": 0, "failed": 0}
        for t in self._tasks:
            if t.status == "cancelled":
                continue
            out["all"] += 1
            if t.status in ACTIVE_STATES:
                out["active"] += 1
            elif t.status == "completed":
                out["completed"] += 1
            elif t.status == "error":
                out["failed"] += 1
        return out

    def category_counts(self):
        out = {}
        for t in self._tasks:
            if t.status == "cancelled":
                continue
            cat = self._category_cached(t)
            out[cat] = out.get(cat, 0) + 1
        return out

    def total_speed(self):
        return sum(t.speed or 0.0 for t in self._tasks if t.status == "downloading")


class DownloadDelegate(QStyledItemDelegate):
    """Paints one download card. No child widgets are created."""

    def __init__(self, view, parent=None):
        super().__init__(parent)
        self.view = view
        self.fonts = Fonts()
        self._fm_title = QFontMetrics(self.fonts.body_bold())
        self._fm_sub = QFontMetrics(self.fonts.tiny())
        self._fm_num = QFontMetrics(self.fonts.num())

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), ROW_HEIGHT)

    # ------------------------------------------------------------------

    def paint(self, painter: QPainter, option, index):
        task = index.data(Qt.ItemDataRole.UserRole)
        if task is None:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        full = option.rect
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)

        self._paint_card(painter, full, hovered, selected)

        name = task.filename or task.url
        left = full.left() + PAD + 18 + 8 + THUMB + 12
        right = full.right() - PAD
        if self.view.actions_visible(task):
            right -= 76

        # --- title ---
        title_rect = QRect(left, full.top() + 12, max(40, right - left), 19)
        painter.setFont(self.fonts.body_bold())
        painter.setPen(QColor(c("text")))
        painter.drawText(
            title_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            self._fm_title.elidedText(name, Qt.TextElideMode.ElideMiddle, title_rect.width()),
        )

        # --- subtitle: size · status ---
        sub_rect = QRect(left, full.top() + 32, max(40, right - left), 16)
        painter.setFont(self.fonts.tiny())
        painter.setPen(QColor(status_color(task)))
        status = STATUS_TEXT.get(task.status, task.status)
        if task.status == "error" and task.error_msg:
            status = f"Error: {task.error_msg}"
        from utils.helpers import format_size

        size_txt = format_size(task.total_size) if task.total_size else "—"
        sub = f"{status}   ·   {size_txt}"
        painter.drawText(
            sub_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            self._fm_sub.elidedText(sub, Qt.TextElideMode.ElideRight, sub_rect.width()),
        )

        # --- icon badge / thumbnail ---
        self._paint_badge(painter, task, full, hovered)

        # --- progress ---
        bar_w = max(60, right - left)
        bar_rect = QRectF(left, full.top() + 52, bar_w, 4)
        track = QColor(c("track"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(bar_rect, 2, 2)

        pct = task.progress or 0.0
        if pct > 0:
            fill_w = max(4.0, bar_w * min(pct, 100.0) / 100.0)
            painter.setBrush(QColor(status_color(task)))
            painter.drawRoundedRect(QRectF(bar_rect.left(), bar_rect.top(), fill_w, 4), 2, 2)

        # --- right column: speed / eta ---
        self._paint_metrics(painter, task, full, right)

        if self.view.actions_visible(task):
            self.paint_actions(painter, full, task)

        painter.restore()

    # ------------------------------------------------------------------

    def _paint_card(self, painter, rect, hovered, selected):
        radius = 10.0
        if selected:
            fill = QColor(c("accent_soft"))
            border = QColor(c("accent"))
        elif hovered:
            fill = QColor(c("hover"))
            border = QColor(c("border_strong"))
        else:
            fill = QColor(c("surface"))
            border = QColor(c("border"))
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect).adjusted(0, 2, 0, -2), radius, radius)
        painter.setPen(QPen(border, 1))
        painter.setBrush(fill)
        painter.drawPath(path)

    def _paint_badge(self, painter, task, rect, hovered):
        x = rect.left() + PAD + 18 + 8
        y = rect.top() + (rect.height() - THUMB) // 2
        box = QRectF(x, y, THUMB, THUMB)

        done = task.status == "completed"
        bg = QColor(c("success") if done else "accent_soft")
        bg.setAlpha(46 if done else 40)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(box, 9, 9)

        data = task.to_dict()
        if data.get("_torrent"):
            name = "magnet"
        elif data.get("_media"):
            name = "film"
        else:
            from core.categorizer import categorize

            name = icons.CATEGORY_ICONS.get(categorize(task.filename or ""), "file")

        col = c("accent") if not done else c("success")
        if task.status == "error":
            col = c("error")
        elif task.status == "paused":
            col = c("warning")

        dpr = painter.device().devicePixelRatio() or 1.0
        pm = icons.pixmap(name, col, 19, dpr)
        painter.drawPixmap(
            int(box.center().x() - 9.5), int(box.center().y() - 9.5), pm
        )

    def _paint_metrics(self, painter, task, rect, right):
        from utils.helpers import format_eta, format_speed, format_speed_compact

        pct_x = right - PCT_W
        speed_x = pct_x - PCT_GAP - METRIC_W
        if speed_x <= rect.left() + 200:
            return

        active = task.status in ACTIVE_STATES
        if active and task.speed:
            speed = format_speed(task.speed)
            if task.to_dict().get("_torrent"):
                # Two rates plus "/s" overflowed the column and got elided
                # away, so torrents use the compact form.
                up = getattr(task, "upload_speed", 0)
                speed = (
                    f"↓{format_speed_compact(task.speed)}"
                    f" ↑{format_speed_compact(up)}"
                )
            eta = format_eta(task.eta) if task.eta and task.eta >= 0 else "—"
        else:
            speed = ""
            eta = ""
        pct = f"{task.progress or 0:.0f}%" if task.progress else ""

        painter.setFont(self.fonts.num())
        painter.setPen(QColor(c("text_muted")))
        painter.drawText(
            QRect(speed_x, rect.top() + 13, METRIC_W, 18),
            int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            self._fm_num.elidedText(
                speed, Qt.TextElideMode.ElideRight, METRIC_W
            ) if speed else "",
        )
        painter.setFont(self.fonts.tiny())
        painter.setPen(QColor(c("text_dim")))
        painter.drawText(
            QRect(speed_x, rect.top() + 32, METRIC_W, 16),
            int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            self._fm_sub.elidedText(eta, Qt.TextElideMode.ElideRight, METRIC_W),
        )
        painter.setFont(self.fonts.num())
        painter.setPen(QColor(c("text_muted")))
        painter.drawText(
            QRect(pct_x, rect.top() + 12, PCT_W, 18),
            int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            self._fm_num.elidedText(pct, Qt.TextElideMode.ElideRight, PCT_W),
        )

    # ------------------------------------------------------------------

    def editorEvent(self, event, model, option, index):
        from ui import actions

        task = index.data(Qt.ItemDataRole.UserRole)
        if task is None:
            return False

        if event.type() == QEvent.Type.MouseButtonRelease:
            hit = self._hit_zone(event.position().toPoint(), option.rect, task)
            if hit:
                actions.run(self.view, hit, task)
                return True
        return super().editorEvent(event, model, option, index)

    def _hit_zone(self, pos, rect, task):
        """Map a click to ('pause'|'cancel'|'open'|'folder'|'check', None)."""
        y = pos.y() - rect.top()
        if not (0 <= y < rect.height()):
            return None

        if abs(pos.x() - (rect.left() + PAD + 9)) <= 11:
            return "check"

        if not self.view.actions_visible(task):
            return None

        right = rect.right() - PAD
        size = 28
        gap = 6
        for i, name in enumerate(ACTIONS):
            x1 = right - size - i * (size + gap)
            if x1 <= pos.x() < x1 + size:
                return name
        return None

    def paint_actions(self, painter, rect, task):
        """Painted only for hovered/selected rows, drawn by the view overlay."""
        from ui import actions

        right = rect.right() - PAD
        size = 28
        gap = 6
        dpr = painter.device().devicePixelRatio() or 1.0
        for i, name in enumerate(ACTIONS):
            x = right - size - i * (size + gap)
            box = QRect(x, rect.top() + (rect.height() - size) // 2, size, size)
            enabled = actions.available(name, task)
            col = c("text_muted") if enabled else c("text_dim")
            painter.setPen(Qt.PenStyle.NoPen)
            bg = QColor(c("surface_2"))
            painter.setBrush(bg)
            painter.drawRoundedRect(QRectF(box), 7, 7)
            pm = icons.pixmap(ACTION_ICONS.get(name, name), col, 15, dpr)
            painter.drawPixmap(
                int(box.center().x() - 7.5), int(box.center().y() - 7.5), pm
            )
