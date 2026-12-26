"""Thread-safe hand-off between the download engines and the Qt UI.

The engines call their progress/status callbacks from worker threads -- often
many times per second, per segment. The pre-rewrite UI turned each one into an
`after(0)` that rewrote every row's widgets, so the Tk event queue flooded and
the window stalled.

Nothing in this module touches Qt. Worker threads only take a lock and record
an id in a dict; the GUI thread calls `drain()` once per frame and gets back a
single coalesced snapshot. N ticks in one frame therefore cost one repaint.
"""

import threading
from dataclasses import dataclass, field


@dataclass
class Frame:
    """One frame's worth of coalesced engine activity."""

    progress: dict = field(default_factory=dict)
    status: dict = field(default_factory=dict)
    completed: list = field(default_factory=list)
    structure_dirty: bool = False
    seq: int = 0

    @property
    def empty(self):
        return not (
            self.progress or self.status or self.completed or self.structure_dirty
        )

    def touched(self):
        """Every task that changed this frame, progress or status."""
        return set(self.progress) | set(self.status)


class Bridge:
    def __init__(self):
        self._lock = threading.Lock()
        self._progress = {}
        self._status = {}
        self._completed = []
        self._structure_dirty = False
        self._seq = 0

        self.published = 0
        self.drained = 0
        self.coalesced = 0

    # ------------------------------------------------------------------
    # Called from engine worker threads.
    # ------------------------------------------------------------------

    def publish_progress(self, task):
        with self._lock:
            self._progress[id(task)] = task
            self.published += 1

    def publish_status(self, task):
        with self._lock:
            self._status[id(task)] = task
            self.published += 1

    def publish_complete(self, task):
        with self._lock:
            self._completed.append(task)
            self.published += 1

    def mark_structure_dirty(self):
        """Call when the task list itself changes (add / remove / restore)."""
        with self._lock:
            self._structure_dirty = True

    # ------------------------------------------------------------------
    # Called from the GUI thread, once per tick.
    # ------------------------------------------------------------------

    def drain(self):
        with self._lock:
            progress = self._progress
            status = self._status
            completed = self._completed
            if not (progress or status or completed or self._structure_dirty):
                return Frame(seq=self._seq)

            frame = Frame(
                progress=dict(progress),
                status=dict(status),
                completed=list(completed),
                structure_dirty=self._structure_dirty,
                seq=self._seq,
            )
            # Swap rather than clear: a publish racing with this lands in the new
            # container instead of mutating the one we are copying.
            self._progress = {}
            self._status = {}
            self._completed = []
            self._structure_dirty = False
            self._seq += 1

            n = len(frame.progress) + len(frame.status) + len(frame.completed)
            self.drained += n
            return frame

    # ------------------------------------------------------------------

    def stats(self):
        with self._lock:
            return {
                "published": self.published,
                "drained": self.drained,
                "coalesced": max(0, self.published - self.drained),
                "frames": self._seq,
            }
