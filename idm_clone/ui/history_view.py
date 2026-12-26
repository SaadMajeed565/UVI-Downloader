"""History page.

Paged, searchable view over the SQLite history written by
`core.history.DownloadHistory`. Queries run on a thread pool so a large history
never blocks the GUI thread.
"""

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


PAGE_SIZE = 50

COLUMNS = ["Name", "Category", "Size", "Status", "When"]


class _Signals(QObject):
    done = Signal(object)


class _Query(QRunnable):
    def __init__(self, fn):
        super().__init__()
        self._fn = fn
        self.signals = _Signals()
        self.setAutoDelete(True)

    def run(self):
        try:
            self.signals.done.emit(self._fn())
        except Exception:
            self.signals.done.emit(None)


class HistoryView(QWidget):
    def __init__(self, history, parent=None):
        super().__init__(parent)
        self.history = history
        self._page = 0
        self._total = 0
        self._rows = []

        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)

        title = QLabel("History")
        title.setObjectName("H1")
        head.addWidget(title)

        self.count_label = QLabel("")
        self.count_label.setObjectName("Muted")
        head.addWidget(self.count_label)
        head.addStretch(1)

        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("Search history…")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(240)
        self.search.textChanged.connect(self._on_search)
        head.addWidget(self.search)

        self.open_btn = QPushButton("Open file")
        self.open_btn.clicked.connect(self._open_current)
        head.addWidget(self.open_btn)

        self.clear_btn = QPushButton("Clear all")
        self.clear_btn.setObjectName("Danger")
        self.clear_btn.clicked.connect(self._clear_all)
        head.addWidget(self.clear_btn)
        lay.addLayout(head)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for i in range(1, len(COLUMNS)):
            header.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemDoubleClicked.connect(lambda _i: self._open_current())
        lay.addWidget(self.table, 1)

        foot = QHBoxLayout()
        self.prev_btn = QPushButton("Previous")
        self.prev_btn.setObjectName("Ghost")
        self.prev_btn.clicked.connect(self._prev_page)
        foot.addWidget(self.prev_btn)

        self.page_label = QLabel("")
        self.page_label.setObjectName("Muted")
        foot.addWidget(self.page_label)
        foot.addStretch(1)

        self.next_btn = QPushButton("Next")
        self.next_btn.setObjectName("Ghost")
        self.next_btn.clicked.connect(self._next_page)
        foot.addWidget(self.next_btn)
        lay.addLayout(foot)

        self.empty = QLabel("Nothing downloaded yet.")
        self.empty.setObjectName("Muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.empty)
        self.empty.setVisible(False)

        self.refresh()

    # ------------------------------------------------------------------

    def refresh(self):
        query = self.search.text().strip()
        offset = self._page * PAGE_SIZE

        def work():
            rows = self.history.search(query, limit=PAGE_SIZE, offset=offset)
            count = self.history.count(query)
            return rows, count

        job = _Query(work)
        job.signals.done.connect(self._apply)
        self.pool.start(job)

    def _apply(self, payload):
        if payload is None:
            return
        rows, count = payload
        self._rows = rows or []
        self._total = count or 0
        self.count_label.setText(f"{self._total} entries")

        self.table.setRowCount(len(self._rows))
        from utils.helpers import format_size, format_time_ago

        for r, entry in enumerate(self._rows):
            values = [
                entry.get("filename") or entry.get("url", ""),
                entry.get("category", "Other"),
                format_size(entry.get("total_size") or 0),
                entry.get("status", ""),
                format_time_ago(entry.get("timestamp", "")),
            ]
            for col, text in enumerate(values):
                item = QTableWidgetItem(str(text))
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, entry)
                self.table.setItem(r, col, item)

        self.empty.setVisible(not self._rows)
        self.table.setVisible(bool(self._rows))
        pages = max(1, (self._total + PAGE_SIZE - 1) // PAGE_SIZE)
        self.page_label.setText(f"Page {self._page + 1} of {pages}")
        self.prev_btn.setEnabled(self._page > 0)
        self.next_btn.setEnabled(self._page + 1 < pages)

    def _on_search(self, _text):
        self._page = 0
        self.refresh()

    def _next_page(self):
        self._page += 1
        self.refresh()

    def _prev_page(self):
        self._page = max(0, self._page - 1)
        self.refresh()

    def _current_entry(self):
        row = self.table.currentRow()
        if row < 0 or row >= len(self._rows):
            return None
        return self._rows[row]

    def _open_current(self):
        import os

        from utils.helpers import open_file

        entry = self._current_entry()
        if not entry:
            return
        path = os.path.join(
            entry.get("download_dir", ""), entry.get("filename", "")
        )
        if os.path.exists(path):
            open_file(path)

    def _clear_all(self):
        from PySide6.QtWidgets import QMessageBox

        if self._total == 0:
            return
        confirm = QMessageBox.question(
            self,
            "Clear history",
            f"Delete all {self._total} history entries?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        self.history.clear()
        self._page = 0
        self.refresh()
