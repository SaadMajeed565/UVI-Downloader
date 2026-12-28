"""Main window.

Owns the download queue, history, updater, auto-shutdown, tray and browser
integration server, and pumps engine events through `ui.bridge.Bridge` into the
list model on a single 16 ms timer.

Everything expensive happens off the GUI thread: yt-dlp probing, thumbnails,
history writes. The GUI thread only ever paints.
"""

import errno
import json
import os
import time
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QMenu,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.browser_integration import BrowserIntegrationServer
from core.categorizer import CATEGORIES, categorize
from core.factory import task_from_state
from core.history import DownloadHistory
from core.proxy import ProxyConfig
from core.queue import DownloadQueue
from core.shutdown import AutoShutdown
from core.updater import UpdateEngine
from ui import icons
from ui.bridge import Bridge
from ui.download_view import DownloadView
from ui.history_view import HistoryView
from ui.sparkline import Sparkline
from ui.theme import Fonts, c, set_mode, stylesheet


def _dpr():
    """Screen scale for the active window, for HiDPI icon rendering."""
    try:
        return float(QGuiApplication.primaryScreen().devicePixelRatio() or 1.0)
    except AttributeError:
        return 1.0


from utils.paths import CONFIG_DIR

SETTINGS_FILE = str(CONFIG_DIR / "settings.json")
STATE_FILES = [
    str(CONFIG_DIR / "state.json"),
    str(CONFIG_DIR / "state_media.json"),
    str(CONFIG_DIR / "state_torrent.json"),
]

TICK_MS = 16
SLOW_MS = 250
GRAPH_POINTS = 90

DEFAULTS = {
    "download_dir": str(Path.home() / "Downloads" / "UVI"),
    "clipboard_monitor": True,
    "max_concurrent": 3,
    "segments": 8,
    "max_retries": 5,
    "global_speed_limit": 0,
    "per_download_limit": 0,
    "proxy_enabled": False,
    "proxy_protocol": "http",
    "proxy_host": "",
    "proxy_port": 8080,
    "proxy_username": "",
    "proxy_password": "",
    "auto_shutdown": {"mode": "off", "delay": 30},
    "browser_integration": True,
    "window_geometry": None,
    # Optional yt-dlp auth (for YouTube bot-check / logged-in sites)
    "yt_cookies_file": "",
    "yt_cookies_from_browser": "",
}

ACTIVE_STATES = ("downloading", "connecting", "queued", "resuming")


def _btn(text, icon_name=None, primary=False, ghost=False):
    b = QPushButton(text)
    if primary:
        b.setObjectName("Primary")
    elif ghost:
        b.setObjectName("Ghost")
    if icon_name:
        b.setIcon(icons.icon(icon_name, c("text") if not primary else "#ffffff", 15))
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


class MainWindow(QMainWindow):
    # Emitted on the browser server's worker thread, delivered on the GUI thread.
    _browser_url = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("UVI — Download Manager")
        self.setMinimumSize(QSize(920, 560))
        self.resize(1180, 720)

        self.fonts = Fonts()
        self.settings = self._load_settings()
        # Fall back to whatever palette is already active rather than forcing
        # dark, so the launcher's choice is not clobbered here.
        set_mode(self.settings.get("theme") or c("name"))

        self.bridge = Bridge()
        self.history = DownloadHistory()
        self.updater = UpdateEngine()
        self.queue = DownloadQueue(max_concurrent=self.settings.get("max_concurrent", 3))
        self.queue.on_status_change(self.bridge.publish_status)
        self.queue.on_progress(self.bridge.publish_progress)
        self.queue.on_complete(self._on_complete)

        self.shutdown = AutoShutdown(
            mode=self.settings.get("auto_shutdown", {}).get("mode", "off"),
            delay_seconds=self.settings.get("auto_shutdown", {}).get("delay", 30),
        )
        self.shutdown.set_queue(self.queue)

        self._last_graph_push = 0.0
        self._closing = False
        self._tray = None

        self._build_ui()
        self.search.textChanged.connect(self.view.model_.set_query)
        self._restore_geometry()
        self._bind_shortcuts()

        self._tick_timer = QTimer(self)
        self._tick_timer.timeout.connect(self._tick)
        self._tick_timer.start(TICK_MS)

        self._browser_url.connect(self._accept_browser_url)

        self._setup_clipboard()
        self._setup_browser()
        self._notify_browser_error()

        self._tray = self._build_tray()

        self.restore_pending()

    # ==================================================================
    # Construction
    # ==================================================================

    def _build_ui(self):
        central = QWidget()
        central.setObjectName("DialogBody")
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.toolbar = self._build_toolbar()
        root.addWidget(self.toolbar)

        self.batch_bar = self._build_batch_bar()
        self.batch_bar.setVisible(False)
        root.addWidget(self.batch_bar)

        body = QWidget()
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        self.sidebar = self._build_sidebar()
        body_layout.addWidget(self.sidebar)

        self.pages = QStackedWidget()
        self.pages.setObjectName("Pages")
        self.downloads_page = self._build_downloads_page()
        self.history_page = HistoryView(self.history, self)
        self.pages.addWidget(self.downloads_page)
        self.pages.addWidget(self.history_page)
        body_layout.addWidget(self.pages, 1)

        root.addWidget(body, 1)
        self.statusbar_widget = self._build_statusbar()
        root.addWidget(self.statusbar_widget)

        self.setCentralWidget(central)
        self.statusBar().hide()

    def _build_toolbar(self):
        bar = QWidget()
        bar.setObjectName("Toolbar")
        bar.setFixedHeight(56)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(14, 0, 14, 0)
        lay.setSpacing(8)

        self.add_btn = _btn("Add URL", "plus", primary=True)
        self.add_btn.clicked.connect(self.open_add_dialog)
        lay.addWidget(self.add_btn)

        self.pause_all_btn = _btn("", "pause", ghost=True)
        self.pause_all_btn.setFixedWidth(34)
        self.pause_all_btn.setToolTip("Pause all  (Ctrl+P)")
        self.pause_all_btn.clicked.connect(self.pause_all)
        lay.addWidget(self.pause_all_btn)

        self.resume_all_btn = _btn("", "play", ghost=True)
        self.resume_all_btn.setFixedWidth(34)
        self.resume_all_btn.setToolTip("Resume all")
        self.resume_all_btn.clicked.connect(self.resume_all)
        lay.addWidget(self.resume_all_btn)

        self.clear_btn = _btn("", "trash", ghost=True)
        self.clear_btn.setFixedWidth(34)
        self.clear_btn.setToolTip("Clear finished")
        self.clear_btn.clicked.connect(self.clear_finished)
        lay.addWidget(self.clear_btn)

        lay.addSpacing(10)

        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("Search downloads…")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(240)
        search_wrap = QWidget()
        sw = QHBoxLayout(search_wrap)
        sw.setContentsMargins(0, 0, 0, 0)
        sw.addWidget(self.search)
        lay.addWidget(search_wrap)

        lay.addStretch(1)

        self.sort_btn = QPushButton("Sort: Default")
        self.sort_btn.setObjectName("Ghost")
        self.sort_btn.setIcon(icons.icon("sort", c("text_muted"), 15))
        self.sort_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sort_btn.setMenu(self._build_sort_menu())
        lay.addWidget(self.sort_btn)

        self.page_btn = _btn("", "list", ghost=True)
        self.page_btn.setFixedWidth(34)
        self.page_btn.setToolTip("History  (Ctrl+H)")
        self.page_btn.clicked.connect(self.toggle_history)
        lay.addWidget(self.page_btn)

        self.theme_btn = _btn("", "moon" if c("name") == "dark" else "sun", ghost=True)
        self.theme_btn.setFixedWidth(34)
        self.theme_btn.setToolTip("Toggle theme")
        self.theme_btn.clicked.connect(self.toggle_theme)
        lay.addWidget(self.theme_btn)

        self.settings_btn = _btn("", "gear", ghost=True)
        self.settings_btn.setFixedWidth(34)
        self.settings_btn.setToolTip("Settings  (Ctrl+,)")
        self.settings_btn.clicked.connect(self.open_settings)
        lay.addWidget(self.settings_btn)

        return bar

    def _build_sort_menu(self):
        from PySide6.QtGui import QActionGroup

        menu = QMenu(self)
        group = QActionGroup(menu)
        group.setExclusive(True)
        labels = [
            ("default", "Default (queue order)"),
            ("name", "Name"),
            ("size", "Size"),
            ("progress", "Progress"),
            ("speed", "Speed"),
            ("eta", "Time remaining"),
            ("status", "Status"),
        ]
        for key, label in labels:
            act = QAction(label, menu)
            act.setCheckable(True)
            act.setChecked(key == "default")
            act.triggered.connect(lambda _c, k=key: self._apply_sort(k))
            group.addAction(act)
            menu.addAction(act)
        self._sort_group = group
        return menu

    def _build_sidebar(self):
        bar = QWidget()
        bar.setObjectName("Sidebar")
        bar.setFixedWidth(196)
        lay = QVBoxLayout(bar)
        lay.setContentsMargins(10, 14, 10, 12)
        lay.setSpacing(2)

        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self._nav_buttons = {}
        self._nav_counts = {}

        filters = [("all", "All", "grid"), ("active", "Active", "download"),
                   ("completed", "Completed", "check"), ("failed", "Failed", "alert")]
        for key, label, ic in filters:
            lay.addWidget(self._nav_row(key, label, ic))

        sep = QFrame()
        sep.setObjectName("Divider")
        sep.setFrameShape(QFrame.Shape.HLine)
        lay.addSpacing(10)
        lay.addWidget(sep)
        lay.addSpacing(10)

        self._cat_label = QLabel("CATEGORIES")
        self._cat_label.setObjectName("SectionLabel")
        lay.addWidget(self._cat_label)
        lay.addSpacing(4)

        self._cat_buttons = {}
        self._cat_counts = {}
        for cat in list(CATEGORIES.keys()) + ["Torrents"]:
            if cat == "Torrents":
                continue
            b = self._nav_row("cat:" + cat, cat, icons.CATEGORY_ICONS.get(cat, "file"),
                              group="cats")
            self._cat_buttons[cat] = b
            lay.addWidget(b)

        lay.addStretch(1)
        self._clip_label = QLabel("")
        self._clip_label.setObjectName("Dim")
        self._clip_label.setWordWrap(True)
        lay.addWidget(self._clip_label)
        return bar

    def _nav_row(self, key, label, icon_name, group="nav"):
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(8, 5, 8, 5)
        lay.setSpacing(9)

        icon = QLabel()
        icon.setPixmap(icons.pixmap(icon_name, c("text_muted"), 16, _dpr()))
        icon.setFixedWidth(18)
        icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(icon)

        text = QLabel(label)
        text.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(text, 1)

        count = QLabel("0")
        count.setObjectName("Dim")
        count.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(count)

        from PySide6.QtWidgets import QPushButton

        btn = QPushButton()
        btn.setObjectName("Ghost")
        btn.setFlat(True)
        btn.setFixedHeight(30)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet("QPushButton#Ghost{background:transparent;border:none;}")
        btn.clicked.connect(lambda _c, k=key: self._apply_nav(k))

        # Overlay the row content on top of the flat button.
        lay.setContentsMargins(0, 0, 0, 0)
        btn.setLayout(lay)
        btn.setContentsMargins(8, 5, 8, 5)

        if group == "nav":
            self._nav_buttons[key] = btn
            self._nav_counts[key] = count
        else:
            self._cat_counts[label] = count
            self._cat_buttons[label] = btn
        self._icons_by_key = getattr(self, "_icons_by_key", {})
        self._icons_by_key[key] = (icon, count)
        return btn

    def _build_downloads_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 14, 16, 10)
        lay.setSpacing(0)

        self.view = DownloadView()
        self.view.controller = self
        self.view.context_requested.connect(self.show_context_menu)
        self.view.activated_task.connect(self.open_task_target)
        self.view.selection_changed.connect(self._update_batch_bar)
        lay.addWidget(self.view, 1)

        self.empty_state = self._build_empty_state()
        lay.addWidget(self.empty_state)
        self.empty_state.setVisible(False)
        return page

    def _build_empty_state(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.setSpacing(10)

        icon = QLabel()
        icon.setPixmap(icons.pixmap("download", c("text_dim"), 44, _dpr()))
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(icon)

        title = QLabel("No downloads yet")
        title.setObjectName("H2")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(title)

        sub = QLabel("Paste a link or press Ctrl+N to add one.")
        sub.setObjectName("Muted")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(sub)
        return w

    def _build_batch_bar(self):
        bar = QWidget()
        bar.setObjectName("BatchBar")
        bar.setFixedHeight(44)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(16, 0, 16, 0)
        lay.setSpacing(8)

        self.batch_label = QLabel("0 selected")
        self.batch_label.setObjectName("small_bold")
        lay.addWidget(self.batch_label)
        lay.addSpacing(6)

        b = _btn("Pause", "pause")
        b.clicked.connect(lambda: self._batch_action("pause"))
        lay.addWidget(b)
        b = _btn("Resume", "play")
        b.clicked.connect(lambda: self._batch_action("resume"))
        lay.addWidget(b)
        b = _btn("Cancel", "x", ghost=True)
        b.clicked.connect(lambda: self._batch_action("cancel"))
        lay.addWidget(b)
        b = _btn("Remove", "trash", ghost=True)
        b.clicked.connect(lambda: self._batch_action("remove"))
        lay.addWidget(b)

        lay.addStretch(1)
        b = _btn("Clear", ghost=True)
        b.clicked.connect(lambda: self.view.clear_checked())
        lay.addWidget(b)
        b = _btn("Select all")
        b.clicked.connect(lambda: self.view.check_all())
        lay.addWidget(b)
        return bar

    def _build_statusbar(self):
        bar = QWidget()
        bar.setObjectName("StatusBar")
        bar.setFixedHeight(34)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(14, 0, 14, 0)
        lay.setSpacing(16)

        self.sparkline = Sparkline()
        lay.addWidget(self.sparkline)

        self.status_speed = QLabel("—")
        self.status_speed.setObjectName("num")
        lay.addWidget(self.status_speed)

        self.status_active = QLabel("")
        self.status_active.setObjectName("Muted")
        lay.addWidget(self.status_active)

        self.status_queue = QLabel("")
        self.status_queue.setObjectName("Muted")
        lay.addWidget(self.status_queue)

        self.status_total = QLabel("")
        self.status_total.setObjectName("Muted")
        lay.addWidget(self.status_total)

        lay.addStretch(1)
        return bar

    # ==================================================================
    # Bridge pump
    # ==================================================================

    def _tick(self):
        frame = self.bridge.drain()
        if frame.progress or frame.status or frame.completed:
            self.view.model_.touch(
                list(frame.progress.values()) + list(frame.status.values())
            )

        now = time.monotonic()
        if now - self._last_graph_push >= SLOW_MS / 1000.0:
            self._last_graph_push = now
            self._refresh_status()

    def _on_complete(self, task):
        try:
            entry = task.to_dict()
            entry["category"] = (
                "Torrents"
                if entry.get("_torrent")
                else categorize(entry.get("filename", "") or "")
            )
            from utils.helpers import timestamp_now

            entry["timestamp"] = timestamp_now()
            self.history.add(entry)
        except Exception:
            pass
        self.bridge.publish_complete(task)

    # ==================================================================
    # Status
    # ==================================================================

    def _refresh_status(self):
        from utils.helpers import format_speed

        model = self.view.model_
        counts = model.counts()
        total_speed = model.total_speed()

        self.status_speed.setText(format_speed(total_speed))
        self.status_active.setText(
            f"{counts['active']} active / {self.queue.max_concurrent}"
        )
        self.status_queue.setText(f"{len(self.queue.get_queued())} queued")
        self.status_total.setText(
            f"{counts['all']} downloads · {counts['completed']} done"
        )
        self.sparkline.push(total_speed)

        for key, n in counts.items():
            lbl = self._nav_counts.get(key)
            if lbl:
                lbl.setText(str(n))
                lbl.setVisible(n > 0)

        per_cat = model.category_counts()
        for cat, lbl in self._cat_counts.items():
            lbl.setText(str(per_cat.get(cat, 0)))

        has_any = counts["all"] > 0
        self.empty_state.setVisible(not has_any)
        self.view.setVisible(has_any)

        self.pause_all_btn.setEnabled(counts["active"] > 0)
        self.resume_all_btn.setEnabled(
            any(t.status == "paused" for t in model.all_tasks())
        )
        self.clear_btn.setEnabled(
            counts["completed"] > 0 or counts["failed"] > 0
        )

    def _update_batch_bar(self):
        n = len(self.view.checked_tasks())
        self.batch_bar.setVisible(n > 0)
        self.batch_label.setText(f"{n} selected" if n != 1 else "1 selected")

    # ==================================================================
    # Controller API (called by ui.actions)
    # ==================================================================

    def toggle_pause(self, task):
        if task.status in ACTIVE_STATES:
            self.queue.pause(task)
        elif task.status == "paused":
            self.queue.resume(task)
        self.view.model_.touch([task])

    def cancel_task(self, task):
        self.queue.cancel(task)
        self.view.drop_checked(task)
        self.view.model_.remove_task(task)
        self._refresh_status()
        self._update_batch_bar()

    def toggle_checked(self, task):
        self.view.toggle_checked(task)

    def open_file(self, task):
        from utils.helpers import open_file

        if task.status != "completed":
            return
        path = os.path.join(task.download_dir, task.filename)
        if os.path.exists(path):
            open_file(path)

    def open_folder(self, task):
        from utils.helpers import open_folder

        if task.status != "completed":
            return
        path = os.path.join(task.download_dir, task.filename)
        if os.path.exists(path):
            open_folder(path)

    def open_task_target(self, task):
        if task.status == "completed":
            self.open_file(task)
        elif task.status in ACTIVE_STATES:
            self.toggle_pause(task)

    # ==================================================================
    # Bulk actions
    # ==================================================================

    def pause_all(self):
        for t in self.view.model_.all_tasks():
            if t.status in ACTIVE_STATES:
                self.queue.pause(t)
        self.view.model_.invalidate()
        self._refresh_status()

    def resume_all(self):
        for t in self.view.model_.all_tasks():
            if t.status == "paused":
                self.queue.resume(t)
        self.view.model_.invalidate()
        self._refresh_status()

    def clear_finished(self):
        model = self.view.model_
        for t in list(model.all_tasks()):
            if t.status in ("completed", "error", "cancelled"):
                model.remove_task(t)
        self._refresh_status()

    def _batch_action(self, action):
        tasks = self.view.checked_tasks()
        for t in tasks:
            if action == "pause":
                self.toggle_pause(t)
            elif action == "resume":
                if t.status == "paused":
                    self.queue.resume(t)
            elif action == "cancel":
                self.queue.cancel(t)
                self.view.model_.remove_task(t)
            elif action == "remove":
                self.queue.cancel(t)
                self.view.model_.remove_task(t)
        if action in ("cancel", "remove"):
            self.view.clear_checked()
        self._refresh_status()
        self._update_batch_bar()

    # ==================================================================
    # Context menu
    # ==================================================================

    def show_context_menu(self, task, global_pos):
        menu = QMenu(self)
        s = task.status
        if s == "paused":
            menu.addAction(icons.icon("play", c("text"), 15), "Resume",
                           lambda: self.toggle_pause(task))
        elif s in ACTIVE_STATES:
            menu.addAction(icons.icon("pause", c("text"), 15), "Pause",
                           lambda: self.toggle_pause(task))
            menu.addAction(icons.icon("x", c("text"), 15), "Cancel",
                           lambda: self.cancel_task(task))
        elif s == "completed":
            menu.addAction(icons.icon("file", c("text"), 15), "Open file",
                           lambda: self.open_file(task))
            menu.addAction(icons.icon("folder", c("text"), 15), "Show in folder",
                           lambda: self.open_folder(task))
        menu.addSeparator()

        from utils.helpers import open_folder

        menu.addAction(icons.icon("folder", c("text"), 15), "Open download folder",
                       lambda: open_folder(task.download_dir))
        menu.addAction(icons.icon("copy" if "copy" in icons._PAINTERS else "file",
                                  c("text"), 15), "Copy link",
                       lambda: QGuiApplication.clipboard().setText(task.url))
        menu.addSeparator()
        menu.addAction(icons.icon("trash", c("text"), 15), "Remove from list",
                       lambda: self.cancel_task(task))
        menu.exec(global_pos)

    # ==================================================================
    # Dialogs / pages
    # ==================================================================

    def open_add_dialog(self, url=None, filename=None):
        from ui.dialogs import AddUrlDialog

        dlg = AddUrlDialog(
            self,
            initial_url=url,
            initial_filename=filename,
            default_dir=self.settings["download_dir"],
            default_segments=self.settings.get("segments", 4),
        )
        dlg.task_built.connect(self.add_task)
        dlg.open()

    def open_settings(self):
        from ui.dialogs import SettingsDialog

        dlg = SettingsDialog(self, dict(self.settings), self.save_settings, self.updater)
        if dlg.exec():
            self.save_settings(dlg.result_settings())

    def toggle_history(self):
        if self.pages.currentIndex() == 0:
            self.pages.setCurrentIndex(1)
            self.history_page.refresh()
        else:
            self.pages.setCurrentIndex(0)

    def _apply_nav(self, key):
        self.pages.setCurrentIndex(0)
        if key.startswith("cat:"):
            cat = key[4:]
            model = self.view.model_
            model.set_category(None if model._category == cat else cat)
        else:
            self.view.model_.set_filter(key)
        self._refresh_status()

    def _apply_sort(self, key):
        self.view.model_.set_sort(key)
        labels = {
            "default": "Default", "name": "Name", "size": "Size",
            "progress": "Progress", "speed": "Speed", "eta": "Time left",
            "status": "Status",
        }
        self.sort_btn.setText(f"Sort: {labels.get(key, key.title())}")

    # ==================================================================
    # Adding tasks
    # ==================================================================

    def add_task(self, task):
        self.queue.add(task, priority=getattr(task, "priority", 1))
        self.view.model_.add_task(task)
        self.bridge.mark_structure_dirty()
        self.shutdown.arm()
        self._refresh_status()

    def add_urls_from_browser(self, url, filename=None):
        self.open_add_dialog(url=url)

    # ==================================================================
    # Clipboard
    # ==================================================================

    def _setup_clipboard(self):
        self._clipboard_seen = set()
        self._clip_enabled = self.settings.get("clipboard_monitor", True)
        clip = QGuiApplication.clipboard()
        clip.dataChanged.connect(self._on_clipboard)
        self._clip_last = None

    def _on_clipboard(self):
        if not self._clip_enabled or self._closing:
            return
        text = QGuiApplication.clipboard().text().strip()
        if not text or text == self._clip_last:
            return
        if not (text.startswith("http://") or text.startswith("https://")
                or text.startswith("magnet:?")):
            return
        self._clip_last = text
        if text in self._clipboard_seen:
            return
        self._clipboard_seen.add(text)
        if len(self._clipboard_seen) > 200:
            self._clipboard_seen = set(list(self._clipboard_seen)[-100:])
        self._clip_label.setText("Link copied — Ctrl+N to add")
        self.open_add_dialog(url=text)

    # ==================================================================
    # Browser integration
    # ==================================================================

    def _setup_browser(self):
        self.browser = None
        self.browser_error = None
        if not self.settings.get("browser_integration", True):
            return
        server = BrowserIntegrationServer(self._on_browser_url)
        try:
            server.start()
        except OSError as exc:
            # Almost always another instance already owns the port. Say so
            # instead of silently leaving capture broken.
            if exc.errno in (errno.EADDRINUSE, 48, 98):
                self.browser_error = (
                    f"Browser integration is unavailable: port "
                    f"{server.port} is already in use. Another copy of IDM "
                    f"Clone may still be running."
                )
            else:
                self.browser_error = f"Browser integration failed to start: {exc}"
            return
        except Exception as exc:
            self.browser_error = f"Browser integration failed to start: {exc}"
            return
        self.browser = server

    def _notify_browser_error(self):
        if not self.browser_error:
            return
        QTimer.singleShot(
            1200,
            lambda: QMessageBox.warning(
                self, "Browser integration", self.browser_error
            ),
        )

    def _on_browser_url(self, url, filename=None):
        # Called on the HTTP server's worker thread. A signal is the only safe
        # way to hop to the GUI thread: QTimer.singleShot(0, ...) started from a
        # thread without an event loop never fires.
        self._browser_url.emit(url, filename)

    def _accept_browser_url(self, url, filename=None):
        self.open_add_dialog(url=url, filename=filename)

    # ==================================================================
    # Tray
    # ==================================================================

    def _build_tray(self):
        from ui.tray import SystemTray

        return SystemTray(self)

    # ==================================================================
    # Settings / state
    # ==================================================================

    def _load_settings(self):
        loaded = {}
        if os.path.exists(SETTINGS_FILE):
            try:
                with open(SETTINGS_FILE) as f:
                    loaded = json.load(f)
            except Exception:
                loaded = {}
        for k, v in DEFAULTS.items():
            loaded.setdefault(k, v)
        return loaded

    def save_settings(self, settings):
        was = self._clip_enabled
        self.settings.update(settings)
        self.queue.max_concurrent = int(self.settings.get("max_concurrent", 3))
        self.shutdown.mode = self.settings.get("auto_shutdown", {}).get("mode", "off")
        self.shutdown.delay = self.settings.get("auto_shutdown", {}).get("delay", 30)
        self._clip_enabled = self.settings.get("clipboard_monitor", True)

        self._apply_global_limit()

        want_browser = self.settings.get("browser_integration", True)
        if want_browser and self.browser is None:
            self.browser = BrowserIntegrationServer(self._on_browser_url)
            try:
                self.browser.start()
            except Exception:
                self.browser = None
        elif not want_browser and self.browser is not None:
            self.browser.stop()
            self.browser = None

        os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
        tmp = SETTINGS_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.settings, f, indent=2)
        os.replace(tmp, SETTINGS_FILE)
        if was != self._clip_enabled:
            self._clip_enabled = self.settings.get("clipboard_monitor", True)

    def _apply_global_limit(self):
        limit = int(self.settings.get("global_speed_limit", 0) or 0)
        for t in self.view.model_.all_tasks():
            try:
                t.set_speed_limit(limit)
            except Exception:
                pass

    def _proxy(self):
        return ProxyConfig(
            enabled=self.settings.get("proxy_enabled", False),
            protocol=self.settings.get("proxy_protocol", "http"),
            host=self.settings.get("proxy_host", ""),
            port=int(self.settings.get("proxy_port", 8080) or 8080),
            username=self.settings.get("proxy_username", ""),
            password=self.settings.get("proxy_password", ""),
        )

    def restore_pending(self):
        restored = 0
        for path in STATE_FILES:
            if not os.path.exists(path):
                continue
            try:
                with open(path) as f:
                    raw = json.load(f)
            except Exception:
                continue

            if isinstance(raw, dict):
                entries = list(raw.values())
            elif isinstance(raw, list):
                entries = raw
            else:
                continue

            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                try:
                    task = task_from_state(entry, self.settings, self._proxy())
                except Exception:
                    continue
                if task is None:
                    continue

                # Don't auto-start completed/cancelled tasks; keep paused ones paused.
                status = entry.get("status", "")
                if status in ("completed", "cancelled"):
                    continue
                if status in ("paused", "error"):
                    task.status = "paused"
                    self.view.model_.add_task(task)
                    restored += 1
                    continue

                task.status = "queued"
                self.queue.add(task, priority=getattr(task, "priority", 1))
                self.view.model_.add_task(task)
                restored += 1

        if restored:
            self.bridge.mark_structure_dirty()
            self._refresh_status()

    def _restore_geometry(self):
        geo = self.settings.get("window_geometry")
        if not geo:
            return
        try:
            if isinstance(geo, dict):
                self.setGeometry(
                    geo["x"], geo["y"], geo["w"], geo["h"]
                )
            elif isinstance(geo, (list, tuple)) and len(geo) == 4:
                self.setGeometry(*geo)
        except Exception:
            pass

    def _save_state(self):
        rect = self.geometry()
        self.settings["window_geometry"] = {
            "x": rect.x(), "y": rect.y(), "w": rect.width(), "h": rect.height()
        }
        try:
            os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
            with open(SETTINGS_FILE, "w") as f:
                json.dump(self.settings, f, indent=2)
        except Exception:
            pass

    # ==================================================================
    # Theme
    # ==================================================================

    def toggle_theme(self):
        new_mode = "light" if c("name") == "dark" else "dark"
        self.settings["theme"] = new_mode
        set_mode(new_mode)
        QApplication.instance().setStyleSheet(stylesheet(new_mode))
        self.theme_btn.setIcon(
            icons.icon("sun" if new_mode == "dark" else "moon", c("text_muted"), 15)
        )
        self._restyle_icons()
        self.view.viewport().update()
        self._save_settings_quiet()

    def _restyle_icons(self):
        for key, (icon, _count) in getattr(self, "_icons_by_key", {}).items():
            name = key[4:] if key.startswith("cat:") else key
            if key.startswith("cat:"):
                ic = icons.CATEGORY_ICONS.get(name, "file")
            else:
                ic = {
                    "all": "grid", "active": "download", "completed": "check",
                    "failed": "alert",
                }.get(name, "file")
            icon.setPixmap(icons.pixmap(ic, c("text_muted"), 16, _dpr()))
        self.sort_btn.setIcon(icons.icon("sort", c("text_muted"), 15, _dpr()))

    def _save_settings_quiet(self):
        try:
            with open(SETTINGS_FILE, "w") as f:
                json.dump(self.settings, f, indent=2)
        except Exception:
            pass

    # ==================================================================
    # Shortcuts
    # ==================================================================

    def _bind_shortcuts(self):
        def sc(seq, fn):
            a = QShortcut(QKeySequence(seq), self)
            a.activated.connect(fn)

        sc("Ctrl+Q", self.close)
        sc("Ctrl+N", lambda: self.open_add_dialog())
        sc("Ctrl+H", self.toggle_history)
        sc("Ctrl+D", self.open_settings)
        sc("Ctrl+L", self.search.setFocus)
        sc("Ctrl+F", self.search.setFocus)
        sc("Ctrl+P", self.pause_all)
        sc("Ctrl+,", self.open_settings)

    # ==================================================================
    # Shutdown
    # ==================================================================

    def closeEvent(self, event):
        if self._tray is not None and self._tray.available and not self._closing:
            event.ignore()
            self.hide()
            return

        self._closing = True
        self._tick_timer.stop()
        self._save_state()
        for t in self.view.model_.all_tasks():
            try:
                if t.status in ACTIVE_STATES:
                    t.pause()
                    # Ensure state is persisted for resumable engines.
                    if hasattr(t, "save_state"):
                        t.save_state()
            except Exception:
                pass
        if self.browser is not None:
            try:
                self.browser.stop()
            except Exception:
                pass
        event.accept()
