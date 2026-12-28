"""Add URL and Settings dialogs.

All probing (yt-dlp detection, HEAD requests, thumbnails) runs on a
QThreadPool; results come back through signals, so the GUI thread never blocks.
"""

import os

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.factory import make_task
from ui.quality_list import QualityList
from ui.theme import Fonts, c, stylesheet


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)


class _Job(QRunnable):
    def __init__(self, fn):
        super().__init__()
        self._fn = fn
        self.signals = _Signals()
        self.setAutoDelete(True)

    def run(self):
        try:
            result = self._fn()
        except Exception as exc:  # noqa: BLE001
            self._emit(self.signals.failed, str(exc))
        else:
            self._emit(self.signals.done, result)

    def _emit(self, signal, value):
        # The owning dialog can be closed while this job is still running, which
        # deletes the signal object. Dropping the result is correct; raising
        # here would surface as "Signal source has been deleted" on stderr.
        try:
            signal.emit(value)
        except RuntimeError:
            pass


# Strong references to in-flight jobs. Without this, Python may collect a job
# while the pool thread is still inside run().
_live_jobs = set()


def _run_async(pool, fn, on_done, on_fail=None):
    job = _Job(fn)
    job.signals.done.connect(on_done)
    if on_fail is not None:
        job.signals.failed.connect(on_fail)

    def _release(*_args):
        _live_jobs.discard(job)

    job.signals.done.connect(_release)
    job.signals.failed.connect(_release)
    _live_jobs.add(job)
    pool.start(job)
    return job


# ==========================================================================
# Add URL
# ==========================================================================


class AddUrlDialog(QDialog):
    task_built = Signal(object)

    def __init__(self, parent=None, initial_url=None, initial_filename=None,
                 default_dir=None, default_segments=4):
        super().__init__(parent)
        self.setWindowTitle("Add download")
        self.setModal(False)
        self.resize(700, 700)
        self.setMinimumSize(QSize(560, 480))
        self.setStyleSheet(stylesheet())

        self.fonts = Fonts()
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(4)
        self.thumbs = None

        self.default_dir = default_dir or str(
            os.path.expanduser("~/Downloads/UVI")
        )
        self.default_segments = default_segments

        self._seq = 0
        self._kind = "direct"
        self._presets = []
        self._preset_rows = []
        self._thumbnail_url = ""
        # Auto-generated name bookkeeping: the same video fetched at two
        # resolutions would otherwise share one name and overwrite itself.
        self._auto_title = ""
        self._name_edited = False
        self._playlist_entries = []
        self._playlist_selected = set()
        self._playlist_page = 0
        self._playlist_loaded = 0
        self._playlist_total = 0

        self._build()

        if initial_url:
            self.url_edit.setText(initial_url)
            from PySide6.QtCore import QTimer

            QTimer.singleShot(120, self._analyze)
        if initial_filename:
            self.name_edit.setText(initial_filename)

    # -- construction --------------------------------------------------

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(14)

        title = QLabel("Add download")
        title.setObjectName("H1")
        root.addWidget(title)

        # --- URL row ---
        url_row = QHBoxLayout()
        url_row.setSpacing(8)
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("Paste a link, magnet URI or .torrent URL")
        self.url_edit.returnPressed.connect(self._analyze)
        url_row.addWidget(self.url_edit, 1)

        self.analyze_btn = QPushButton("Analyze")
        self.analyze_btn.setObjectName("Primary")
        self.analyze_btn.clicked.connect(self._analyze)
        url_row.addWidget(self.analyze_btn)
        root.addLayout(url_row)

        self.status = QLabel("")
        self.status.setObjectName("Muted")
        root.addWidget(self.status)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setFixedHeight(3)
        self.progress.setVisible(False)
        root.addWidget(self.progress)

        # --- tabs ---
        self.tabs = QTabWidget()
        self.tabs.setVisible(False)
        self.tabs.addTab(self._build_direct_tab(), "File")
        self.tabs.addTab(self._build_video_tab(), "Video")
        self.tabs.addTab(self._build_playlist_tab(), "Playlist")
        self.tabs.addTab(self._build_torrent_tab(), "Torrent")
        root.addWidget(self.tabs, 1)

        # --- buttons + per-download options ---
        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        buttons.addWidget(QLabel("Priority"))
        self.priority_combo = QComboBox()
        for label, value in (("Low", 1), ("Normal", 2), ("High", 3)):
            self.priority_combo.addItem(label, value)
        self.priority_combo.setCurrentIndex(1)
        buttons.addWidget(self.priority_combo)

        buttons.addSpacing(8)
        buttons.addWidget(QLabel("Speed limit"))
        self.limit_combo = QComboBox()
        for label, value in (
            ("Unlimited", 0), ("128 KB/s", 128 * 1024), ("512 KB/s", 512 * 1024),
            ("1 MB/s", 1024 * 1024), ("5 MB/s", 5 * 1024 * 1024),
            ("20 MB/s", 20 * 1024 * 1024),
        ):
            self.limit_combo.addItem(label, value)
        buttons.addWidget(self.limit_combo)

        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.start_btn = QPushButton("Start download")
        self.start_btn.setObjectName("Primary")
        self.start_btn.setEnabled(False)
        self.start_btn.clicked.connect(self._submit)
        buttons.addWidget(self.start_btn)
        root.addLayout(buttons)

    def _build_direct_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(14, 14, 14, 14)
        form = QFormLayout()
        form.setSpacing(10)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Detected from the server")
        # textEdited only fires for real user typing, never for setText(), so
        # it can tell an auto-generated name from one the user took over.
        self.name_edit.textEdited.connect(self._on_name_edited)
        form.addRow("File name", self.name_edit)

        self.dir_edit = QLineEdit(self.default_dir)
        browse = QPushButton("Browse…")
        browse.setObjectName("Ghost")
        browse.clicked.connect(self._pick_dir)
        dir_row = QHBoxLayout()
        dir_row.setSpacing(6)
        dir_row.addWidget(self.dir_edit, 1)
        dir_row.addWidget(browse)
        dir_wrap = QWidget()
        dir_wrap.setLayout(dir_row)
        form.addRow("Save to", dir_wrap)

        self.segments_spin = QSpinBox()
        self.segments_spin.setRange(1, 32)
        self.segments_spin.setValue(min(max(int(self.default_segments), 1), 32))
        self.segments_spin.setSuffix(" connections")
        form.addRow("Connections", self.segments_spin)

        lay.addLayout(form)
        lay.addStretch(1)
        return w

    def _build_video_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(12)

        self.thumb = QLabel()
        self.thumb.setFixedSize(120, 68)
        self.thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb.setStyleSheet(
            f"background:{c('surface_2')};border:1px solid {c('border')};"
            f"border-radius:8px;color:{c('text_dim')};"
        )
        self.thumb.setText("No preview")
        head.addWidget(self.thumb)

        info = QVBoxLayout()
        info.setSpacing(4)
        self.media_title = QLabel("")
        self.media_title.setObjectName("H2")
        self.media_title.setWordWrap(True)
        info.addWidget(self.media_title)
        self.media_meta = QLabel("")
        self.media_meta.setObjectName("Muted")
        info.addWidget(self.media_meta)
        info.addStretch(1)
        head.addLayout(info, 1)
        lay.addLayout(head)

        quality_head = QHBoxLayout()
        quality_head.setSpacing(8)
        qlabel = QLabel("Quality")
        quality_head.addWidget(qlabel, 0)
        self.quality_summary = QLabel("")
        self.quality_summary.setObjectName("Dim")
        quality_head.addWidget(self.quality_summary, 0)
        quality_head.addStretch(1)

        codec_label = QLabel("Codec")
        codec_label.setObjectName("Dim")
        quality_head.addWidget(codec_label, 0)
        self.codec_combo = QComboBox()
        self.codec_combo.setToolTip(
            "Recommended picks the most compatible codec, one row per "
            "resolution. Audio is always listed in full."
        )
        self.codec_combo.currentIndexChanged.connect(self._on_codec_changed)
        quality_head.addWidget(self.codec_combo, 0)
        lay.addLayout(quality_head)

        self.quality_list = QualityList()
        # rows_changed also covers the initial auto-selection, which
        # set_rows makes with signals blocked.
        self.quality_list.rows_changed.connect(self._sync_filename_with_quality)
        self.quality_list.currentRowChanged.connect(self._on_quality_row_changed)
        lay.addWidget(self.quality_list, 1)

        note = QLabel("Merging separate video and audio needs ffmpeg on PATH.")
        note.setObjectName("Dim")
        note.setWordWrap(True)
        lay.addWidget(note)

        # Only shown when the picked stream uses a codec that many players and
        # browsers cannot decode, which otherwise looks like a broken file.
        self.codec_warning = QLabel("")
        self.codec_warning.setObjectName("Dim")
        self.codec_warning.setWordWrap(True)
        self.codec_warning.setVisible(False)
        lay.addWidget(self.codec_warning)
        return w

    def _build_playlist_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        head = QHBoxLayout()
        self.playlist_info = QLabel("No videos loaded")
        self.playlist_info.setObjectName("Muted")
        head.addWidget(self.playlist_info, 1)

        self.select_all_btn = QPushButton("Select all")
        self.select_all_btn.setObjectName("Ghost")
        self.select_all_btn.clicked.connect(lambda: self._select_playlist(True))
        head.addWidget(self.select_all_btn)

        self.select_none_btn = QPushButton("Clear")
        self.select_none_btn.setObjectName("Ghost")
        self.select_none_btn.clicked.connect(lambda: self._select_playlist(False))
        head.addWidget(self.select_none_btn)
        lay.addLayout(head)

        self.playlist_list = QListWidget()
        self.playlist_list.setSelectionMode(
            QListWidget.SelectionMode.NoSelection
        )
        self.playlist_list.itemChanged.connect(self._on_playlist_item_changed)
        lay.addWidget(self.playlist_list, 1)

        self.load_more_btn = QPushButton("Load more")
        self.load_more_btn.setObjectName("Ghost")
        self.load_more_btn.setVisible(False)
        self.load_more_btn.clicked.connect(self._load_playlist_more)
        lay.addWidget(self.load_more_btn)
        return w

    def _build_torrent_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(14, 14, 14, 14)
        form = QFormLayout()
        form.setSpacing(10)

        self.sequential_check = QCheckBox("Sequential download")
        form.addRow("", self.sequential_check)

        self.ratio_combo = QComboBox()
        for label, value in (
            ("Don't seed", 0.0), ("Seed to 100%", 1.0),
            ("Seed to 200%", 2.0), ("Seed to 500%", 5.0),
        ):
            self.ratio_combo.addItem(label, value)
        form.addRow("Stop at ratio", self.ratio_combo)

        self.torrent_info = QLabel("")
        self.torrent_info.setObjectName("Muted")
        self.torrent_info.setWordWrap(True)
        form.addRow("", self.torrent_info)
        lay.addLayout(form)
        lay.addStretch(1)
        return w

    # -- detection -----------------------------------------------------

    def _pick_dir(self):
        path = QFileDialog.getExistingDirectory(self, "Choose folder", self.dir_edit.text())
        if path:
            self.dir_edit.setText(path)

    def _busy(self, on, message=None):
        self.progress.setVisible(on)
        self.analyze_btn.setEnabled(not on)
        if message is not None:
            self.status.setText(message)
        if not on:
            self.status.setText("")

    def _analyze(self):
        url = self.url_edit.text().strip()
        if not url:
            return
        self._seq += 1
        seq = self._seq
        self._busy(True, "Analyzing link…")
        self.start_btn.setEnabled(False)
        _run_async(
            self.pool,
            lambda: self._detect(url),
            lambda res: self._on_detected(seq, res),
            lambda err: self._on_failed(seq, err),
        )

    def _detect(self, url):
        if url.startswith("magnet:") or url.split("?")[0].endswith(".torrent"):
            return {"type": "torrent"}

        from core import media_detector

        if not media_detector.is_available():
            probe = self._probe_direct(url)
            probe["type"] = "direct"
            probe["note"] = "yt-dlp unavailable — downloading the file directly"
            return probe

        # Fast path: for most video URLs (non-playlist), extract formats once.
        # This avoids a second yt-dlp extraction pass.
        from urllib.parse import parse_qs, urlparse
        parsed = urlparse(url)
        qs = parse_qs(parsed.query)
        is_playlist_url = "list" in qs or "/playlist" in parsed.path.lower()
        has_video_id = bool(qs.get("v")) or "youtu.be" in parsed.netloc.lower()

        if not is_playlist_url or has_video_id:
            fetched, _err = media_detector.extract_formats(url)
            if fetched and fetched.get("formats"):
                from core.media_detector import build_stream_rows

                rows = build_stream_rows(fetched)
                if rows:
                    result = {
                        "type": "media",
                        "info": fetched,
                        "presets": rows,
                    }
                    # Only check for playlist when URL clearly indicates one.
                    if is_playlist_url and has_video_id:
                        playlist = media_detector.detect_media_type(url)
                        if playlist.get("type") in ("playlist", "both") and playlist.get("playlist"):
                            return {
                                "type": "both",
                                "video": fetched,
                                "playlist": playlist.get("playlist"),
                                "presets": rows,
                                "info": fetched,
                            }
                    return result

        # Playlist-only or ambiguous URL: detect type.
        result = media_detector.detect_media_type(url)
        dtype = result.get("type")
        if dtype == "playlist":
            return {"type": "playlist", "playlist": result.get("playlist")}
        if dtype == "both":
            # Reuse already-known video info if possible.
            video = result.get("video")
            fetched = None
            if video and video.get("formats"):
                fetched = video
            else:
                fetched, _err = media_detector.extract_formats(url)
            if fetched and fetched.get("formats"):
                from core.media_detector import build_stream_rows
                rows = build_stream_rows(fetched)
                if rows:
                    return {"type": "both", "video": fetched, "playlist": result.get("playlist"), "info": fetched, "presets": rows}
            return {"type": "playlist", "playlist": result.get("playlist")}

        probe = self._probe_direct(url)
        probe["type"] = "direct"
        return probe

    @staticmethod
    def _probe_direct(url):
        out = {"filename": "", "size": 0}
        try:
            import requests

            resp = requests.head(url, allow_redirects=True, timeout=10)
            if resp.status_code >= 400:
                resp = requests.get(url, stream=True, timeout=10, allow_redirects=True)
                resp.close()
            length = resp.headers.get("Content-Length")
            if length and length.isdigit():
                out["size"] = int(length)
            import re
            from urllib.parse import unquote

            cd = resp.headers.get("Content-Disposition", "")
            m = re.search(r"filename\*?=(?:UTF-8'')?[\"']?([^\"';]+)", cd)
            if m:
                out["filename"] = unquote(m.group(1))
            if not out["filename"]:
                out["filename"] = unquote(url.split("/")[-1].split("?")[0])
        except Exception:
            pass
        return out

    def _on_failed(self, seq, message):
        if seq != self._seq:
            return
        self._busy(False)
        self._kind = "direct"
        self.tabs.setCurrentIndex(0)
        self.tabs.setVisible(True)
        self.start_btn.setEnabled(True)
        self._set_status_line("Could not analyze the link — trying a direct download")

    def _set_status_line(self, text, kind=None):
        self.status.setText(text)
        if kind:
            self.status.setObjectName("Muted")

    def _on_detected(self, seq, res):
        if seq != self._seq:
            return
        self._busy(False)
        dtype = res.get("type")

        if dtype == "torrent":
            self._kind = "torrent"
            self.tabs.setCurrentIndex(3)
            self.tabs.setVisible(True)
            self.torrent_info.setText("Magnet link or torrent file detected.")
            self.start_btn.setEnabled(True)
            self._set_status_line("Ready to download torrent")
            return

        if dtype == "media":
            self._apply_media(res.get("info"), res.get("presets"))
            self._kind = "media"
            self.tabs.setCurrentIndex(1)
            self.tabs.setVisible(True)
            self.start_btn.setEnabled(True)
            return

        if dtype == "playlist":
            self._kind = "playlist"
            self.tabs.setCurrentIndex(2)
            self.tabs.setVisible(True)
            self.start_btn.setEnabled(True)
            self._apply_playlist(res.get("playlist"))
            self._set_status_line("Playlist detected")
            return

        if dtype == "both":
            self._apply_media(res.get("video") or res.get("info"), res.get("presets"))
            self._kind = "both"
            self.tabs.setCurrentIndex(1)
            self.tabs.setVisible(True)
            self.start_btn.setEnabled(True)
            self._apply_playlist(res.get("playlist"))
            if not res.get("presets"):
                self._load_formats()
            self._set_status_line("Video and playlist detected")
            return

        # direct
        self._kind = "direct"
        self._auto_title = ""
        self.tabs.setCurrentIndex(0)
        self.tabs.setVisible(True)
        if res.get("filename"):
            self.name_edit.setText(res["filename"])
        if res.get("size"):
            from utils.helpers import format_size

            self.status.setText(f"Size: {format_size(res['size'])}")
        self.start_btn.setEnabled(True)

    def _apply_media(self, info, presets):
        info = info or {}
        # Extractors routinely report titles with trailing spaces or stray
        # newlines, which would end up in the suggested filename.
        title = (info.get("title") or "").strip() or "Unknown title"
        self.media_title.setText(title)
        bits = []
        uploader = info.get("uploader") or info.get("channel")
        if uploader:
            bits.append(uploader)
        duration = info.get("duration") or 0
        if duration:
            bits.append(f"{int(duration // 60)}:{int(duration % 60):02d}")
        if info.get("view_count"):
            bits.append(f"{info['view_count']:,} views")
        self.media_meta.setText("  ·  ".join(bits))
        self._thumbnail_url = info.get("thumbnail") or ""
        if self._thumbnail_url:
            self.thumb.setText("")
            self._load_thumb(self._thumbnail_url)
        self._auto_title = title
        if not self.name_edit.text().strip():
            # Only claim the field as auto-generated when we fill it in;
            # a name already present belongs to the user.
            self._name_edited = False
            self.name_edit.setText(title)
        if presets:
            self._set_presets(presets)

    def _set_presets(self, presets):
        """Accept either legacy (label, spec, info) tuples or stream rows."""
        self._presets = presets or []
        rows = []
        for entry in self._presets:
            if isinstance(entry, dict):
                rows.append(entry)
            else:
                label, spec, info = entry
                if not isinstance(info, dict):
                    # legacy callers passed a bare ext/codec string here
                    info = {}
                rows.append({
                    "group": "video",
                    "kind": "combined",
                    "title": label,
                    "tag": "",
                    "details": "",
                    "filesize": info.get("filesize", 0),
                    "spec": spec,
                    "format_id": info.get("format_id", spec),
                    "info": info,
                    "has_video": info.get("has_video", True),
                    "has_audio": info.get("has_audio", True),
                    "height": info.get("height", 0),
                    "fps": info.get("fps", 0),
                    "codec": "",
                    "codec_key": "",
                })
        # Filter against the normalised rows: self._presets may still hold
        # legacy tuples, which the codec helpers cannot read.
        self._preset_rows = rows
        self._rebuild_codec_choices()
        self._apply_codec_filter()

    def _rebuild_codec_choices(self):
        from core.media_detector import CODEC_ALL, CODEC_RECOMMENDED, video_codec_choices

        keys = video_codec_choices(self._preset_rows)
        current = self.codec_combo.currentData()
        self.codec_combo.blockSignals(True)
        self.codec_combo.clear()
        self.codec_combo.addItem("Recommended", CODEC_RECOMMENDED)
        self.codec_combo.addItem("All codecs", CODEC_ALL)
        for key in keys:
            self.codec_combo.addItem(self._codec_label(key), key)
        self.codec_combo.setEnabled(bool(keys))
        idx = self.codec_combo.findData(current)
        self.codec_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.codec_combo.blockSignals(False)

    @staticmethod
    def _codec_label(key):
        return {
            "h.264": "H.264",
            "vp9": "VP9",
            "av1": "AV1",
            "hevc": "HEVC",
            "vp8": "VP8",
        }.get(key, (key or "").upper())

    def _on_codec_changed(self, _index):
        self._apply_codec_filter()

    def _on_name_edited(self, _text):
        self._name_edited = True

    def _on_quality_row_changed(self, _row):
        self._sync_filename_with_quality()
        self._update_codec_warning()

    def _sync_filename_with_quality(self):
        """Tag an auto-generated name with the selected quality.

        Two downloads of one video at different resolutions would otherwise
        resolve to the same path, and the second would overwrite the first.
        A name the user typed is left alone.
        """
        if not self._auto_title or self._name_edited:
            return
        row = self.quality_list.current_row_data()
        if not row:
            return
        tag = self._quality_tag(row)
        if not tag:
            return
        proposed = f"{self._auto_title} [{tag}]"
        if self.name_edit.text() != proposed:
            self.name_edit.setText(proposed)

    @staticmethod
    def _quality_tag(row):
        """Short quality tag for a stream row, e.g. 1080p, or None."""
        title = (row.get("title") or "").strip()
        if not title:
            return None
        if row.get("kind") == "audio":
            return title
        return title.replace(" ", "")

    def _apply_codec_filter(self):
        from core.media_detector import filter_stream_rows

        codec = self.codec_combo.currentData()
        filtered = filter_stream_rows(self._preset_rows, codec)
        self.quality_list.set_rows(filtered)
        self._update_quality_summary()

    def _update_quality_summary(self):
        rows = self.quality_list.selectable_rows()
        if not rows:
            self.quality_summary.setText("")
            return
        videos = [r for r in rows if r["kind"] != "audio"]
        audio = [r for r in rows if r["kind"] == "audio"]
        best = videos[0]["title"] if videos else "audio only"
        bits = [f"{len(rows)} stream{'s' if len(rows) != 1 else ''}", f"best {best}"]
        if audio:
            bits.append(f"{len(audio)} audio")
        self.quality_summary.setText("  ·  ".join(bits))
        self._update_codec_warning()

    def _update_codec_warning(self):
        """Warn only when the selected video is not H.264.

        HEVC and AV1 files play in VLC and ffmpeg but are frequently silent in
        a browser or a phone gallery, which reads as a corrupt download.
        """
        warning = getattr(self, "codec_warning", None)
        if warning is None:
            return
        row = self.quality_list.current_row_data()
        codec = ((row or {}).get("codec") or "").strip()
        if row and row.get("kind") != "audio" and codec and codec.upper() != "H.264":
            warning.setText(
                f"{codec} is not supported by every browser or phone gallery. "
                "It plays in VLC and most desktop players; switch to H.264 if "
                "the file will not open."
            )
            warning.setVisible(True)
        else:
            warning.setText("")
            warning.setVisible(False)

    def _load_formats(self):
        url = self.url_edit.text().strip()
        if not url or self._presets:
            return
        self._busy(True, "Loading qualities…")

        def work():
            from core.media_detector import build_stream_rows, extract_formats

            fetched, _err = extract_formats(url)
            if not fetched or not fetched.get("formats"):
                return None
            return build_stream_rows(fetched)

        def done(presets):
            self._busy(False)
            if presets:
                self._set_presets(presets)

        _run_async(self.pool, work, done, lambda _e: self._busy(False))

    def _load_thumb(self, url):
        from ui.thumbs import ThumbCache

        if self.thumbs is None:
            self.thumbs = ThumbCache(self)
            self.thumbs.ready.connect(self._on_thumb_ready)
        self._paint_thumb(url)

    def _paint_thumb(self, url):
        if self.thumbs is None:
            return
        pm = self.thumbs.get(url, 120)
        if pm is not None:
            self.thumb.setPixmap(
                pm.scaled(
                    116, 64,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )

    def _on_thumb_ready(self, url):
        if url == self._thumbnail_url:
            self._paint_thumb(url)

    # -- playlist ------------------------------------------------------

    def _apply_playlist(self, info):
        info = info or {}
        title = info.get("title") or "Playlist"
        self._playlist_total = int(info.get("count") or 0)
        self._playlist_loaded = 0
        self._playlist_page = 0
        self._playlist_entries = []
        self._playlist_selected = set()
        self.playlist_list.clear()
        # Playlist entries are already numbered by yt-dlp, so nothing here
        # should be treated as a media name waiting on a quality tag.
        self._auto_title = ""
        if not self.name_edit.text().strip():
            self.name_edit.setText(title)
        self.playlist_info.setText(
            f"{self._playlist_total} videos" if self._playlist_total else "Loading…"
        )
        self._load_playlist_more()

    def _load_playlist_more(self):
        url = self.url_edit.text().strip()
        if not url:
            return
        start = self._playlist_page * 30 + 1
        end = min(start + 29, self._playlist_total or start + 29)
        self.load_more_btn.setEnabled(False)
        _run_async(
            self.pool,
            lambda: __import__(
                "core.media_detector", fromlist=["x"]
            ).extract_playlist_batch(url, start, end),
            self._on_playlist_batch,
            lambda err: self.load_more_btn.setEnabled(True),
        )

    def _on_playlist_batch(self, batch):
        self.load_more_btn.setEnabled(True)
        for entry in batch or []:
            idx = len(self._playlist_entries)
            self._playlist_entries.append(entry)
            item = QListWidgetItem(entry.get("title") or f"video {idx + 1}")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self._playlist_selected.add(idx)
            self.playlist_list.addItem(item)
        self._playlist_loaded = len(self._playlist_entries)
        if self._playlist_total and self._playlist_loaded < self._playlist_total:
            self._playlist_page += 1
            self.load_more_btn.setVisible(True)
            self.load_more_btn.setText(
                f"Load more ({self._playlist_loaded}/{self._playlist_total})"
            )
        else:
            self.load_more_btn.setVisible(False)
        self.playlist_info.setText(
            f"{self._playlist_loaded} of {self._playlist_total} videos"
            if self._playlist_total
            else f"{self._playlist_loaded} videos"
        )

    def _on_playlist_item_changed(self, item):
        idx = self.playlist_list.row(item)
        if item.checkState() == Qt.CheckState.Checked:
            self._playlist_selected.add(idx)
        else:
            self._playlist_selected.discard(idx)

    def _select_playlist(self, value):
        for i in range(self.playlist_list.count()):
            self.playlist_list.item(i).setCheckState(
                Qt.CheckState.Checked if value else Qt.CheckState.Unchecked
            )

    # -- submit --------------------------------------------------------

    def _submit(self):
        url = self.url_edit.text().strip()
        if not url:
            return
        settings = {
            "download_dir": self.dir_edit.text().strip() or self.default_dir,
            "segments": self.segments_spin.value(),
        }
        common = {
            "url": url,
            "filename": self.name_edit.text().strip() or None,
            "priority": self.priority_combo.currentData(),
            "speed_limit": self.limit_combo.currentData() or 0,
        }
        proxy = self._proxy()
        tab = self.tabs.currentIndex()
        emitted = 0

        if self._kind in ("media", "both") and tab == 1:
            spec = dict(common, **self._quality_spec(), kind="media",
                        thumbnail_url=self._thumbnail_url,
                        download_dir=settings["download_dir"])
            self._emit(make_task(spec, settings, proxy))
            emitted = 1
        elif self._kind in ("playlist", "both") and tab == 2:
            for idx, entry in enumerate(self._playlist_entries):
                if idx not in self._playlist_selected:
                    continue
                spec = dict(
                    common,
                    kind="media",
                    format_spec="bestvideo+bestaudio/best",
                    url=entry.get("url")
                    or f"https://www.youtube.com/watch?v={entry.get('id','')}",
                    filename=entry.get("title") or f"video {idx + 1}",
                    thumbnail_url=entry.get("thumbnail", ""),
                    download_dir=settings["download_dir"],
                )
                self._emit(make_task(spec, settings, proxy))
                emitted += 1
        elif self._kind == "torrent" or tab == 3:
            spec = dict(
                common, kind="torrent",
                download_dir=settings["download_dir"],
                sequential=self.sequential_check.isChecked(),
                stop_ratio=self.ratio_combo.currentData() or 0.0,
            )
            self._emit(make_task(spec, settings, proxy))
            emitted = 1
        else:
            spec = dict(common, kind="direct",
                        download_dir=settings["download_dir"],
                        segments=settings["segments"])
            self._emit(make_task(spec, settings, proxy))
            emitted = 1

        if emitted:
            self.accept()

    def _quality_spec(self):
        row = self.quality_list.current_row_data()
        if row:
            # build_stream_rows() already appends "+bestaudio" for video-only
            # rows, so the spec is used verbatim here.
            return {"format_spec": row["spec"]}
        return {"format_spec": "bestvideo+bestaudio/best"}

    def _proxy(self):
        parent = self.parent()
        settings = getattr(parent, "settings", {}) or {}
        from core.proxy import ProxyConfig

        return ProxyConfig(
            enabled=settings.get("proxy_enabled", False),
            protocol=settings.get("proxy_protocol", "http"),
            host=settings.get("proxy_host", ""),
            port=int(settings.get("proxy_port", 8080) or 8080),
            username=settings.get("proxy_username", ""),
            password=settings.get("proxy_password", ""),
        )

    def _emit(self, task):
        if task is not None:
            self.task_built.emit(task)


# ==========================================================================
# Settings
# ==========================================================================


class SettingsDialog(QDialog):
    def __init__(self, parent, settings, on_save, updater=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setModal(True)
        self.resize(640, 560)
        self.setStyleSheet(stylesheet())
        self._settings = dict(settings)
        self._on_save = on_save
        self._updater = updater

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(14)

        title = QLabel("Settings")
        title.setObjectName("H1")
        root.addWidget(title)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._general_tab(), "General")
        self.tabs.addTab(self._speed_tab(), "Speed & queue")
        self.tabs.addTab(self._proxy_tab(), "Proxy")
        self.tabs.addTab(self._updates_tab(), "Updates")
        root.addWidget(self.tabs, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        save = QPushButton("Save")
        save.setObjectName("Primary")
        save.clicked.connect(self._save)
        buttons.addWidget(save)
        root.addLayout(buttons)

    def _general_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 16, 16, 16)
        form = QFormLayout()
        form.setSpacing(10)

        self.dir_edit = QLineEdit(self._settings.get("download_dir", ""))
        browse = QPushButton("Browse…")
        browse.setObjectName("Ghost")
        browse.clicked.connect(self._pick)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self.dir_edit, 1)
        row.addWidget(browse)
        wrap = QWidget()
        wrap.setLayout(row)
        form.addRow("Download folder", wrap)

        self.concurrent_spin = QSpinBox()
        self.concurrent_spin.setRange(1, 16)
        self.concurrent_spin.setValue(int(self._settings.get("max_concurrent", 3)))
        form.addRow("Simultaneous downloads", self.concurrent_spin)

        self.segments_spin = QSpinBox()
        self.segments_spin.setRange(1, 32)
        self.segments_spin.setValue(min(max(int(self._settings.get("segments", 8)), 1), 32))
        self.segments_spin.setSuffix(" per file")
        form.addRow("Default connections", self.segments_spin)

        self.retries_spin = QSpinBox()
        self.retries_spin.setRange(0, 20)
        self.retries_spin.setValue(int(self._settings.get("max_retries", 5)))
        form.addRow("Retries", self.retries_spin)

        self.clipboard_check = QCheckBox("Watch clipboard for links")
        self.clipboard_check.setChecked(
            bool(self._settings.get("clipboard_monitor", True))
        )
        form.addRow("", self.clipboard_check)

        self.browser_check = QCheckBox("Accept downloads from the browser extension")
        self.browser_check.setChecked(
            bool(self._settings.get("browser_integration", True))
        )
        form.addRow("", self.browser_check)

        self.shutdown_combo = QComboBox()
        for label, value in (
            ("Off", "off"), ("Shut down", "shutdown"), ("Sleep", "sleep"),
            ("Hibernate", "hibernate"), ("Quit app", "quit_app"),
        ):
            self.shutdown_combo.addItem(label, value)
        cur = (self._settings.get("auto_shutdown") or {}).get("mode", "off")
        idx = self.shutdown_combo.findData(cur)
        self.shutdown_combo.setCurrentIndex(max(0, idx))
        form.addRow("When downloads finish", self.shutdown_combo)

        self.shutdown_delay = QSpinBox()
        self.shutdown_delay.setRange(0, 3600)
        self.shutdown_delay.setSuffix(" s")
        self.shutdown_delay.setValue(
            int((self._settings.get("auto_shutdown") or {}).get("delay", 30))
        )
        form.addRow("Wait before", self.shutdown_delay)

        lay.addLayout(form)
        lay.addStretch(1)
        return w

    def _speed_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 16, 16, 16)
        form = QFormLayout()
        form.setSpacing(10)

        self.global_limit = QSpinBox()
        self.global_limit.setRange(0, 1024 * 1024 * 512)
        self.global_limit.setSingleStep(1024 * 1024)
        self.global_limit.setSuffix(" bytes/s  (0 = unlimited)")
        self.global_limit.setValue(int(self._settings.get("global_speed_limit", 0)))
        form.addRow("Global limit", self.global_limit)

        self.per_limit = QSpinBox()
        self.per_limit.setRange(0, 1024 * 1024 * 512)
        self.per_limit.setSingleStep(1024 * 1024)
        self.per_limit.setSuffix(" bytes/s  (0 = unlimited)")
        self.per_limit.setValue(int(self._settings.get("per_download_limit", 0)))
        form.addRow("Per-download limit", self.per_limit)

        lay.addLayout(form)
        note = QLabel("Limits apply to new and currently running downloads.")
        note.setObjectName("Dim")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addStretch(1)
        return w

    def _proxy_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 16, 16, 16)
        form = QFormLayout()
        form.setSpacing(10)

        self.proxy_check = QCheckBox("Use a proxy")
        self.proxy_check.setChecked(bool(self._settings.get("proxy_enabled", False)))
        form.addRow("", self.proxy_check)

        self.proxy_proto = QComboBox()
        for v in ("http", "https", "socks5", "socks5h"):
            self.proxy_proto.addItem(v, v)
        idx = self.proxy_proto.findData(self._settings.get("proxy_protocol", "http"))
        self.proxy_proto.setCurrentIndex(max(0, idx))
        form.addRow("Protocol", self.proxy_proto)

        self.proxy_host = QLineEdit(self._settings.get("proxy_host", ""))
        form.addRow("Host", self.proxy_host)

        self.proxy_port = QSpinBox()
        self.proxy_port.setRange(1, 65535)
        self.proxy_port.setValue(int(self._settings.get("proxy_port", 8080) or 8080))
        form.addRow("Port", self.proxy_port)

        self.proxy_user = QLineEdit(self._settings.get("proxy_username", ""))
        form.addRow("Username", self.proxy_user)

        self.proxy_pass = QLineEdit(self._settings.get("proxy_password", ""))
        self.proxy_pass.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Password", self.proxy_pass)

        lay.addLayout(form)
        lay.addStretch(1)
        return w

    def _updates_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        self.update_label = QLabel("")
        self.update_label.setObjectName("Muted")
        self.update_label.setWordWrap(True)
        lay.addWidget(self.update_label)

        row = QHBoxLayout()
        check = QPushButton("Check for updates")
        check.clicked.connect(self._check_updates)
        row.addWidget(check)
        self.update_btn = QPushButton("Update yt-dlp")
        self.update_btn.setObjectName("Primary")
        self.update_btn.clicked.connect(self._do_update)
        row.addWidget(self.update_btn)
        lay.addLayout(row)
        lay.addStretch(1)
        return w

    def _pick(self):
        path = QFileDialog.getExistingDirectory(self, "Download folder", self.dir_edit.text())
        if path:
            self.dir_edit.setText(path)

    def _check_updates(self):
        if self._updater is None:
            self.update_label.setText("Updater unavailable.")
            return
        self.update_btn.setEnabled(False)
        self.update_label.setText("Checking…")
        pool = QThreadPool(self)
        pool.setMaxThreadCount(1)

        def done(info):
            self.update_btn.setEnabled(True)
            if info is None:
                self.update_label.setText("Could not reach the update server.")
            elif getattr(info, "status", "") == "current":
                self.update_label.setText(
                    f"yt-dlp {info.installed} is up to date."
                )
            else:
                self.update_label.setText(
                    f"yt-dlp: {info.installed or '?'} installed, "
                    f"{info.latest or '?'} available."
                )
            pool.clear()

        _run_async(pool, self._updater.check_ytdlp, done)

    def _do_update(self):
        if self._updater is None:
            return
        self.update_btn.setEnabled(False)
        self.update_label.setText("Updating yt-dlp…")
        pool = QThreadPool(self)
        pool.setMaxThreadCount(1)

        def done(result):
            self.update_btn.setEnabled(True)
            if result is None:
                self.update_label.setText("Update failed: no result.")
            elif getattr(result, "status", "") == "current":
                self.update_label.setText(f"yt-dlp updated to {result.installed}.")
            else:
                self.update_label.setText(
                    "yt-dlp update failed: "
                    f"{getattr(result, 'message', '') or getattr(result, 'status', '?')}"
                )
            pool.clear()

        _run_async(pool, self._updater.update_ytdlp, done)

    def result_settings(self):
        out = dict(self._settings)
        out["download_dir"] = self.dir_edit.text().strip()
        out["max_concurrent"] = self.concurrent_spin.value()
        out["segments"] = self.segments_spin.value()
        out["max_retries"] = self.retries_spin.value()
        out["clipboard_monitor"] = self.clipboard_check.isChecked()
        out["browser_integration"] = self.browser_check.isChecked()
        out["auto_shutdown"] = {
            "mode": self.shutdown_combo.currentData(),
            "delay": self.shutdown_delay.value(),
        }
        out["global_speed_limit"] = self.global_limit.value()
        out["per_download_limit"] = self.per_limit.value()
        out["proxy_enabled"] = self.proxy_check.isChecked()
        out["proxy_protocol"] = self.proxy_proto.currentData()
        out["proxy_host"] = self.proxy_host.text().strip()
        out["proxy_port"] = self.proxy_port.value()
        out["proxy_username"] = self.proxy_user.text().strip()
        out["proxy_password"] = self.proxy_pass.text()
        return out

    def _save(self):
        self._on_save(self.result_settings())
        self.accept()
