import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class QueueItem:
    task: object
    priority: int = 1
    added_at: float = 0.0
    scheduled_for: float = 0.0
    retries: int = 0
    max_retries: int = 5


class DownloadQueue:
    def __init__(self, max_concurrent=3):
        self._max_concurrent = max_concurrent
        self._queue = []
        self._active = []
        self._lock = threading.Lock()
        self._status_callback = None
        self._progress_callback = None
        self._complete_callback = None
        self._running = True

    @property
    def max_concurrent(self):
        return self._max_concurrent

    @max_concurrent.setter
    def max_concurrent(self, value):
        self._max_concurrent = value
        self._process()

    def add(self, task, priority=1, scheduled_time=None):
        item = QueueItem(
            task=task,
            priority=priority,
            added_at=time.time(),
            scheduled_for=scheduled_time or 0,
        )
        with self._lock:
            self._queue.append(item)
            self._queue.sort(key=lambda x: (-x.priority, x.added_at))
        task.set_callback(self._progress_callback)
        task.set_status_callback(self._on_task_status)
        self._process()

    def remove(self, task):
        with self._lock:
            self._queue = [q for q in self._queue if q.task is not task]
            self._active = [a for a in self._active if a.task is not task]
        task.cancel()

    def pause(self, task):
        task.pause()

    def resume(self, task):
        with self._lock:
            # If it's already active, ask the task to resume itself.
            for item in self._active:
                if item.task is task:
                    try:
                        task.resume()
                    except Exception:
                        pass
                    return
            # If it's waiting in queue, let normal processing start it.
            for item in self._queue:
                if item.task is task:
                    item.scheduled_for = 0
                    self._process()
                    return

        # Paused tasks are no longer in active/queue; re-add so the queue runs them.
        self.add(task, priority=getattr(task, "priority", 1))

    def cancel(self, task):
        task.cancel()
        with self._lock:
            self._queue = [q for q in self._queue if q.task is not task]
            self._active = [a for a in self._active if a.task is not task]
        self._process()

    def get_all(self):
        with self._lock:
            return [item.task for item in self._queue + self._active]

    def get_active(self):
        with self._lock:
            return [item.task for item in self._active]

    def get_queued(self):
        with self._lock:
            return [item.task for item in self._queue]

    def move_up(self, task):
        with self._lock:
            for i, item in enumerate(self._queue):
                if item.task is task and i > 0:
                    self._queue[i], self._queue[i-1] = self._queue[i-1], self._queue[i]
                    break

    def move_down(self, task):
        with self._lock:
            for i, item in enumerate(self._queue):
                if item.task is task and i < len(self._queue) - 1:
                    self._queue[i], self._queue[i+1] = self._queue[i+1], self._queue[i]
                    break

    def _process(self):
        with self._lock:
            now = time.time()
            ready = [q for q in self._queue if q.scheduled_for <= now]
            not_ready = [q for q in self._queue if q.scheduled_for > now]
            self._queue = not_ready

            if ready:
                print(f"[Queue] {len(ready)} ready, {len(self._active)} active / {self._max_concurrent} max")

            while len(self._active) < self._max_concurrent and ready:
                item = ready.pop(0)
                self._active.append(item)
                print(f"[Queue] Starting: {item.task.filename}")
                threading.Thread(target=self._run_task, args=(item,), daemon=True).start()

            if ready:
                self._queue = ready + self._queue

    def _run_task(self, item):
        task = item.task
        try:
            task.start()
        except Exception:
            if task.status not in ("cancelled", "completed"):
                task.status = "error"
                if not getattr(task, "error_msg", ""):
                    task.error_msg = "Task failed to start"

        # Some tasks (e.g. torrents) return immediately from start() and run in
        # their own threads. Wait for a terminal state before deciding whether
        # to retry/remove from the active slot.
        # - Media downloads block inside yt-dlp hooks while paused, so "paused"
        #   is not terminal for them.
        # - Torrent downloads keep a monitor thread alive while paused, so
        #   "paused" is not terminal for them either.
        is_media = hasattr(task, "format_spec") and hasattr(task, "playlist")
        is_torrent = hasattr(task, "info_hash") and hasattr(task, "sequential")
        terminal = {"completed", "error", "cancelled"}
        if not is_media and not is_torrent:
            terminal.add("paused")
        while task.status not in terminal:
            time.sleep(0.5)

        with self._lock:
            if item in self._active:
                self._active.remove(item)

        if task.status == "completed":
            if self._complete_callback:
                self._complete_callback(task)
        elif task.status == "error" and item.retries < item.max_retries and not getattr(task, "_cancelled", False):
            item.retries += 1
            delay = min(2 ** item.retries, 60)
            item.scheduled_for = time.time() + delay
            # Reset transient flags for retryable engines.
            task._cancelled = False
            task._paused = False
            task.status = "queued"
            with self._lock:
                self._queue.append(item)
        elif task.status == "error":
            if self._complete_callback:
                self._complete_callback(task)

        self._process()

    def _on_task_status(self, task):
        if self._status_callback:
            self._status_callback(task)

    def on_status_change(self, callback):
        self._status_callback = callback

    def on_progress(self, callback):
        self._progress_callback = callback

    def on_complete(self, callback):
        self._complete_callback = callback
