import os
import time
from dataclasses import dataclass

import requests


class NoRangeSupportError(Exception):
    """Server does not support byte-range requests for this file."""


@dataclass
class Segment:
    id: int
    start: int
    end: int
    downloaded: int = 0
    speed: float = 0.0
    active: bool = False
    completed: bool = False
    retries: int = 0
    superseded: bool = False


class SegmentDownloader:
    CHUNK_SIZE = 1024 * 1024  # 1MB chunks reduce Python overhead on fast links
    MAX_RETRIES = 5
    RETRY_DELAYS = [1, 2, 4, 8, 16]

    def __init__(self, url, segment, temp_path, session, speed_limiter=None, proxy=None, progress_cb=None, allow_range=True):
        self.url = url
        self.segment = segment
        # `temp_path` is the target output file path (in-place mode). We keep the
        # argument name for compatibility with existing callers/tests.
        self.temp_path = temp_path
        self.session = session
        self.speed_limiter = speed_limiter
        self.proxy = proxy
        self.progress_cb = progress_cb
        self.allow_range = allow_range
        self._cancelled = False
        self._paused = False

    def run(self):
        self.segment.active = True
        self.segment.completed = False

        current_start = self.segment.start + self.segment.downloaded

        for attempt in range(self.MAX_RETRIES + 1):
            if self._cancelled:
                self.segment.active = False
                return False

            while self._paused and not self._cancelled:
                time.sleep(0.2)

            if self._cancelled:
                self.segment.active = False
                return False

            # In in-place mode the target file is preallocated; progress is tracked
            # by segment state (persisted by engine). Clamp to segment bounds.
            max_len = self.segment.end - self.segment.start + 1
            if self.segment.downloaded > max_len:
                self.segment.downloaded = max_len
            current_start = self.segment.start + self.segment.downloaded
            if current_start > self.segment.end:
                self.segment.active = False
                return True

            try:
                use_range = bool(self.allow_range)
                headers = {"Range": f"bytes={current_start}-{self.segment.end}"} if use_range else {}
                proxies = {"http": self.proxy, "https": self.proxy} if self.proxy else None

                resp = self.session.get(
                    self.url, headers=headers, proxies=proxies,
                    stream=True, timeout=(15, 60)
                )

                if resp.status_code == 416:
                    raise NoRangeSupportError(
                        f"Server rejected byte range for {self.url}"
                    )
                resp.raise_for_status()

                cr = resp.headers.get("Content-Range", "")
                if use_range and not cr and resp.status_code == 200:
                    # Server ignored Range and is sending the full body.
                    if self.segment.start == 0:
                        # Full-file segment: restart from beginning and accept the body.
                        current_start = 0
                        self.segment.downloaded = 0
                        use_range = False
                    else:
                        # Subrange requested but server returned full body; cannot safely
                        # continue this multi-segment layout.
                        raise NoRangeSupportError("Server ignored Range header for partial segment")
                elif use_range and cr:
                    try:
                        start = int(cr.split(" ")[1].split("-")[0])
                        if start > current_start:
                            current_start = start
                            self.segment.downloaded = start - self.segment.start
                    except (ValueError, IndexError):
                        pass

                expected = self.segment.end - current_start + 1
                received = 0

                # Write directly into the final/preallocated file at the correct offset.
                mode = "r+b" if os.path.exists(self.temp_path) else "wb"
                with open(self.temp_path, mode) as f:
                    f.seek(current_start)
                    last_update = time.time()
                    chunk_start = time.time()
                    chunk_bytes = 0

                    for chunk in resp.iter_content(chunk_size=self.CHUNK_SIZE):
                        if self._cancelled:
                            self.segment.active = False
                            return False

                        while self._paused and not self._cancelled:
                            time.sleep(0.2)

                        if self._cancelled:
                            self.segment.active = False
                            return False

                        if not chunk:
                            continue

                        f.write(chunk)

                        if self.speed_limiter:
                            self.speed_limiter.wait(len(chunk))

                        received += len(chunk)
                        self.segment.downloaded += len(chunk)

                        now = time.time()
                        chunk_bytes += len(chunk)
                        elapsed = now - chunk_start
                        if elapsed >= 0.5:
                            self.segment.speed = chunk_bytes / elapsed
                            chunk_bytes = 0
                            chunk_start = now

                        if now - last_update >= 0.2 and self.progress_cb:
                            self.progress_cb(self.segment.id, self.segment.downloaded, self.segment.speed)
                            last_update = now

                if not use_range:
                    # No range support / full-body response: we can only trust what arrived.
                    self.segment.downloaded = min(self.segment.end - self.segment.start + 1, received)

                if received < expected:
                    current_start = self.segment.start + self.segment.downloaded
                    self.segment.retries += 1
                    if attempt < self.MAX_RETRIES:
                        delay = self.RETRY_DELAYS[min(attempt, len(self.RETRY_DELAYS) - 1)]
                        time.sleep(delay)
                        continue
                    self.segment.active = False
                    return False

                return True

            except requests.RequestException:
                self.segment.retries += 1
                if attempt < self.MAX_RETRIES:
                    delay = self.RETRY_DELAYS[min(attempt, len(self.RETRY_DELAYS) - 1)]
                    time.sleep(delay)
                else:
                    self.segment.active = False
                    return False

        self.segment.active = False
        return False

    def cancel(self):
        self._cancelled = True

    def pause(self):
        self._paused = True

    def resume(self):
        self._paused = False
