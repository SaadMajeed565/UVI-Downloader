"""Bounded thumbnail cache.

The old ui/widgets.py started one `threading.Thread` per row on every refresh.
Here a single QThreadPool with four threads serves every request and each url is
fetched at most once. The worker only decodes bytes -- QPixmap construction is
thread-unsafe, so it happens in a GUI-thread slot.
"""

from collections import OrderedDict

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QImage, QPixmap

MAX_ENTRIES = 200
_MISS = object()


class _Fetch(QRunnable):
    def __init__(self, url, size, cache):
        super().__init__()
        self.url = url
        self.size = size
        self.cache = cache
        self.setAutoDelete(True)

    def run(self):
        data = None
        try:
            import requests

            resp = requests.get(self.url, timeout=10)
            resp.raise_for_status()
            data = resp.content
        except Exception:
            data = None
        self.cache.fetched.emit(self.url, data)


class ThumbCache(QObject):
    fetched = Signal(str, object)
    ready = Signal(str)

    def __init__(self, parent=None, max_entries=MAX_ENTRIES):
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(4)
        self._entries = OrderedDict()
        self._pending = set()
        self._max = max_entries
        self.fetched.connect(self._on_fetched)

    def get(self, url, size=80):
        """Cached QPixmap, or None while a fetch is in flight."""
        if not url:
            return None
        key = (url, size)
        hit = self._entries.get(key, _MISS)
        if hit is not _MISS:
            self._entries.move_to_end(key)
            return None if hit is None else hit
        if key in self._pending:
            return None
        self._pending.add(key)
        self._pool.start(_Fetch(url, size, self))
        return None

    def _on_fetched(self, url, data):
        sizes = [k[1] for k in self._pending if k[0] == url]
        if data:
            image = QImage()
            if image.loadFromData(data):
                for size in sizes:
                    scaled = image.scaled(
                        size,
                        size,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    self._entries[(url, size)] = QPixmap.fromImage(scaled)
                    self._entries.move_to_end((url, size))
        for size in sizes:
            self._pending.discard((url, size))
            self._entries.setdefault((url, size), None)
        while len(self._entries) > self._max:
            self._entries.popitem(last=False)
        self.ready.emit(url)

    def clear(self):
        self._entries.clear()
