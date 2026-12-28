import os
import time
import json
import threading
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import unquote

import requests

from utils.paths import CONFIG_DIR

from core.segment import SegmentDownloader, Segment, NoRangeSupportError
from core.limiter import SpeedLimiter
from core.proxy import ProxyConfig


class CancelledError(Exception):
    """Download was cancelled by the user."""


class DownloadTask:
    STATE_FILE = str(CONFIG_DIR / "state.json")
    DEFAULT_DIR = str(Path.home() / "Downloads" / "UVI")
    MIN_SEGMENT_SIZE = 512 * 1024
    MAX_SEGMENTS = 16
    DEFAULT_SEGMENTS = 4

    def __init__(self, url, filename=None, download_dir=None, segments=None,
                 speed_limit=0, proxy: ProxyConfig = None, priority=1):
        self.url = url
        self.filename = filename or ""
        self.download_dir = download_dir or self.DEFAULT_DIR
        self.segment_count = min(segments or self.DEFAULT_SEGMENTS, self.MAX_SEGMENTS)
        self.speed_limit = speed_limit
        self.proxy = proxy
        self.priority = priority
        self.status = "idle"
        self.error_msg = ""
        self.total_size = 0
        self.downloaded = 0
        self.speed = 0.0
        self.eta = -1
        self.progress = 0.0
        self.segments = []
        self._session = None
        self._pool = None
        self._paused = False
        self._cancelled = False
        self._lock = threading.Lock()
        self._start_time = 0.0
        self._speed_samples = []
        self._limiter = SpeedLimiter(speed_limit)
        self._callback = None
        self._status_callback = None
        self.temp_dir = ""
        self._segment_downloaders = []
        self._segment_speeds = {}
        self._pending_ranges = []
        self._running_downloaded = 0
        self._state_save_counter = 0
        self._segment_last_bytes = {}
        self._monitor_generation = 0
        self._ranges_supported = True

    def session(self):
        if self._session is None:
            with self._lock:
                if self._session is None:
                    self._session = requests.Session()
                    self._session.headers.update({
                        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                                      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                        "Accept-Encoding": "gzip, deflate, br",
                        "Accept": "*/*",
                        "Connection": "keep-alive",
                    })
                    adapter = requests.adapters.HTTPAdapter(
                        pool_connections=16, pool_maxsize=32,
                        max_retries=0, pool_block=False
                    )
                    self._session.mount("http://", adapter)
                    self._session.mount("https://", adapter)
        return self._session

    def set_callback(self, cb):
        self._callback = cb

    def set_status_callback(self, cb):
        self._status_callback = cb

    def _target_part_path(self):
        # Single in-place partial file (no per-segment part files / merge copy).
        name = self._sanitize(self.filename or "download")
        return os.path.join(self.download_dir, name + ".uvi.part")

    def _prepare_target_file(self):
        path = self._target_part_path()
        self.temp_dir = path  # kept for compatibility with older state/cleanup paths
        os.makedirs(self.download_dir, exist_ok=True)
        if not os.path.exists(path):
            with open(path, "wb") as f:
                if self.total_size > 0:
                    f.truncate(self.total_size)
        else:
            # Ensure file is at least large enough (helps resume after partial prealloc).
            if self.total_size > 0:
                with open(path, "r+b") as f:
                    f.truncate(self.total_size)
        return path

    def start(self):
        self._paused = False
        self._cancelled = False
        self.status = "connecting"
        self._notify_status()

        os.makedirs(self.download_dir, exist_ok=True)

        try:
            info = self._fetch_file_info()
            self.total_size = info["size"]
            safe_name = self._sanitize(self.filename)
            self.filename = safe_name

            if self.total_size == 0:
                self.status = "error"
                self.error_msg = "Empty file"
                self._notify_status()
                return

            supports_ranges = self._supports_ranges(info)
            self._ranges_supported = bool(supports_ranges and self.total_size >= self.MIN_SEGMENT_SIZE)
            if not self._ranges_supported:
                self.segment_count = 1

            # Adaptive segment count for faster downloads on large files.
            if self._ranges_supported:
                if self.total_size >= 100 * 1024 * 1024:
                    desired = 16
                elif self.total_size >= 20 * 1024 * 1024:
                    desired = 8
                elif self.total_size >= 5 * 1024 * 1024:
                    desired = 4
                else:
                    desired = 2
                self.segment_count = max(self.segment_count, desired)

            self.segment_count = min(self.segment_count, self.MAX_SEGMENTS)
            self.segment_count = max(1, self.segment_count)

            self._prepare_target_file()

            # If we have a restored segment layout and a partial target file, resume it.
            can_resume = (
                supports_ranges and
                self.segments and
                os.path.exists(self._target_part_path()) and
                any((not s.superseded and s.downloaded > 0) for s in self.segments)
            )

            self._segment_downloaders.clear()
            if can_resume:
                self._download_segments(resume=True)
            else:
                self._allocate_segments(preserve_existing=False)
                self._download_segments(resume=False)

        except CancelledError:
            self.status = "cancelled"
            self._notify_status()
        except Exception as e:
            if not self._cancelled:
                self.status = "error"
                self.error_msg = str(e)
                self._notify_status()

    def _fetch_file_info(self):
        proxies = {"http": self.proxy.url(), "https": self.proxy.url()} if self.proxy and self.proxy.enabled else None
        resp = self.session().head(self.url, proxies=proxies, timeout=15, allow_redirects=True)
        resp.raise_for_status()

        size_str = resp.headers.get("Content-Length")
        size = int(size_str) if size_str else 0

        cd = resp.headers.get("Content-Disposition", "")
        if not self.filename:
            import re
            match = re.search(r'filename\*?=(?:UTF-8\'\')?["\']?([^"\';]+)', cd)
            if match:
                self.filename = unquote(match.group(1))
            else:
                self.filename = unquote(self.url.split("/")[-1].split("?")[0])

        if not self.filename:
            self.filename = "download"

        return {
            "size": size,
            "accept_ranges": resp.headers.get("Accept-Ranges", "").lower() == "bytes",
            "content_type": resp.headers.get("Content-Type", ""),
            "last_modified": resp.headers.get("Last-Modified", ""),
            "etag": resp.headers.get("ETag", ""),
        }

    def _supports_ranges(self, info):
        return info["accept_ranges"]

    def _allocate_segments(self, preserve_existing=False):
        if not preserve_existing or not self.segments:
            self.segments = []
            seg_size = self.total_size // self.segment_count
            for i in range(self.segment_count):
                start = i * seg_size
                end = (i + 1) * seg_size - 1 if i < self.segment_count - 1 else self.total_size - 1
                self.segments.append(Segment(id=i, start=start, end=end, downloaded=0))
            return

        # Preserve existing layout/progress (used for resume). Progress comes from
        # persisted segment state; the target file is a single preallocated .part.
        for seg in self.segments:
            if seg.superseded:
                continue
            max_len = max(0, seg.end - seg.start + 1)
            seg.downloaded = min(max(0, seg.downloaded), max_len)

    def _seed_progress(self):
        total = 0
        self._segment_last_bytes = {}
        for seg in self.segments:
            if seg.superseded:
                continue
            size = max(0, seg.downloaded)
            self._segment_last_bytes[seg.id] = size
            total += size
        self._running_downloaded = total
        self.downloaded = total
        if self.total_size > 0:
            self.progress = min(100.0, (total / self.total_size) * 100)

    def _download_segments(self, resume=False):
        self.status = "downloading"
        if not self._start_time:
            self._start_time = time.time()
        self._notify_status()

        if not resume:
            self._segment_speeds.clear()
            self._pending_ranges.clear()
            self._segment_downloaders.clear()
            fast_count = max(1, self.segment_count if self.total_size > 50 * 1048576 else
                             2 if self.total_size > 5 * 1048576 else 1)
            actual_workers = min(fast_count, self.total_size // max(1, self.MIN_SEGMENT_SIZE))
            actual_workers = max(1, min(actual_workers, self.MAX_SEGMENTS, self.segment_count))
            self.segment_count = actual_workers
            self._allocate_segments(preserve_existing=False)
        else:
            self._segment_downloaders.clear()
            self._allocate_segments(preserve_existing=True)

        self._seed_progress()

        # If everything is already downloaded (e.g. resumed after all parts done), merge.
        if all((s.superseded or s.downloaded >= (s.end - s.start + 1)) for s in self.segments):
            for s in self.segments:
                if not s.superseded:
                    s.completed = True
            self._merge()
            return

        with ThreadPoolExecutor(max_workers=max(1, self.segment_count)) as executor:
            futures = {}
            target_path = self._target_part_path()
            for seg in self.segments:
                if seg.superseded:
                    continue
                if seg.downloaded >= (seg.end - seg.start + 1):
                    seg.completed = True
                    seg.active = False
                    continue
                self._segment_speeds[seg.id] = self._segment_speeds.get(seg.id, 0.0)
                dl = SegmentDownloader(
                    url=self.url, segment=seg, temp_path=target_path,
                    session=self.session(), speed_limiter=self._limiter,
                    proxy=self.proxy.url() if self.proxy and self.proxy.enabled else None,
                    progress_cb=self._on_segment_progress,
                    allow_range=bool(self._ranges_supported),
                )
                self._segment_downloaders.append(dl)
                futures[executor.submit(dl.run)] = (seg, dl)

            self._monitor_generation += 1
            gen = self._monitor_generation
            monitor_thread = threading.Thread(target=self._monitor_speed, args=(gen,), daemon=True)
            monitor_thread.start()

            rebalance_thread = threading.Thread(target=self._rebalance_loop, args=(gen,), daemon=True)
            rebalance_thread.start()

            no_range_support = False
            for future in as_completed(futures):
                seg, dl = futures[future]
                seg_failed = False
                try:
                    result = future.result()
                    if result:
                        seg.completed = True
                        seg.active = False
                    else:
                        seg_failed = True
                except NoRangeSupportError:
                    no_range_support = True
                    for f in futures:
                        f.cancel()
                    break
                except Exception:
                    seg_failed = True

                if seg_failed and not seg.superseded and not seg.completed:
                    seg.active = False
                    remaining = seg.end - (seg.start + seg.downloaded) + 1
                    if remaining > 0 and not no_range_support:
                        resume_start = max(seg.start + seg.downloaded, seg.start)
                        original_end = seg.end
                        if seg.downloaded > 0:
                            # Keep the bytes we already have as a completed prefix segment,
                            # and only download the remaining range.
                            seg.end = seg.start + seg.downloaded - 1
                            seg.completed = True
                        else:
                            seg.superseded = True
                        self._pending_ranges.append((resume_start, original_end))

                if self._cancelled or self._paused:
                    for f in futures:
                        f.cancel()
                    break

        if no_range_support:
            self._ranges_supported = False
            self.segment_count = 1
            self._segment_downloaders.clear()
            self._pending_ranges.clear()
            self.segments = [Segment(id=0, start=0, end=max(0, self.total_size - 1), downloaded=0)]
            # Rewrite from scratch into the single target file.
            self._prepare_target_file()
            self._seed_progress()
            self._download_segments(resume=True)
            return
        if self._pending_ranges and not self._cancelled and not self._paused:
            self._download_pending_ranges()
            return
        if not self._cancelled and not self._paused:
            incomplete = [s for s in self.segments if not s.superseded and not s.completed]
            if incomplete:
                self.status = "error"
                self.error_msg = "Download incomplete: some segments failed"
                self._notify_status()
            else:
                self._merge()

    def _download_pending_ranges(self):
        if not self._pending_ranges:
            incomplete = [s for s in self.segments if not s.superseded and not s.completed]
            if not incomplete and not self._cancelled and not self._paused:
                self._merge()
            return

        pending = list(self._pending_ranges)
        self._pending_ranges.clear()
        target_path = self._target_part_path()
        with ThreadPoolExecutor(max_workers=min(4, len(pending))) as executor:
            fallback_futures = {}
            for i, (start, end) in enumerate(pending):
                seg_id = 9000 + int(time.time() * 1000) % 100000 + i
                seg = Segment(id=seg_id, start=start, end=end, downloaded=0)
                self.segments.append(seg)
                dl = SegmentDownloader(
                    url=self.url, segment=seg, temp_path=target_path,
                    session=self.session(), speed_limiter=self._limiter,
                    proxy=self.proxy.url() if self.proxy and self.proxy.enabled else None,
                    progress_cb=self._on_segment_progress,
                    allow_range=bool(self._ranges_supported),
                )
                self._segment_downloaders.append(dl)
                fallback_futures[executor.submit(dl.run)] = (seg, dl)

            all_failed = True
            for future in as_completed(fallback_futures):
                seg, dl = fallback_futures[future]
                try:
                    if future.result():
                        seg.completed = True
                        seg.active = False
                        all_failed = False
                    else:
                        seg.active = False
                except Exception:
                    seg.active = False

            if self._cancelled or self._paused:
                return
            if all_failed:
                self.status = "error"
                self.error_msg = "Download failed — all segments exhausted"
                self._notify_status()
                return

        incomplete = [s for s in self.segments if not s.superseded and not s.completed]
        if incomplete and not self._cancelled and not self._paused:
            self.status = "error"
            self.error_msg = "Download incomplete: some ranges failed"
            self._notify_status()
            return
        if not self._cancelled and not self._paused:
            self._merge()

    def _on_segment_progress(self, seg_id, bytes_downloaded, seg_speed):
        with self._lock:
            prev = self._segment_last_bytes.get(seg_id, 0)
            delta = bytes_downloaded - prev
            self._segment_last_bytes[seg_id] = bytes_downloaded
            self._running_downloaded += delta
            self.downloaded = self._running_downloaded
            if self.total_size > 0:
                self.progress = (self._running_downloaded / self.total_size) * 100
                remaining = self.total_size - self._running_downloaded
                avg_speed = self.speed if self.speed > 0 else seg_speed
                self.eta = remaining / avg_speed if avg_speed > 0 else -1
        self._state_save_counter += 1
        if self._state_save_counter >= 25:
            self._state_save_counter = 0
            self.save_state()
        if self._callback:
            self._callback(self)

    def _monitor_speed(self, generation=0):
        last_bytes = self._running_downloaded
        last_time = time.time()
        while (self.status == "downloading" and not self._cancelled and not self._paused
               and generation == self._monitor_generation):
            time.sleep(0.5)
            if self._cancelled or self._paused or generation != self._monitor_generation:
                break
            with self._lock:
                now = time.time()
                elapsed = now - last_time
                current = self._running_downloaded
                diff = current - last_bytes
                if elapsed > 0:
                    self.speed = max(0.0, diff / elapsed)
                    self._speed_samples.append(self.speed)
                    if len(self._speed_samples) > 20:
                        self._speed_samples.pop(0)
                last_bytes = current
                last_time = now

    def _rebalance_loop(self, generation=0):
        startup = 3.0
        time.sleep(startup)
        while (self.status == "downloading" and not self._cancelled and not self._paused
               and generation == self._monitor_generation):
            time.sleep(2.0)
            if (self._cancelled or self._paused or self.status != "downloading"
                    or generation != self._monitor_generation):
                break
            with self._lock:
                active_dls = [d for d in self._segment_downloaders if not d.segment.completed and d.segment.active]
                if len(active_dls) < 2:
                    continue
                speeds = [d.segment.speed for d in active_dls if d.segment.speed > 0]
                if not speeds:
                    continue
                avg = sum(speeds) / len(speeds)
                for dl in active_dls:
                    seg = dl.segment
                    if seg.speed > 0 and seg.speed < avg * 0.15:
                        remaining = seg.end - (seg.start + seg.downloaded) + 1
                        if remaining > 1024 * 1024:
                            # Cancel the slow segment; the main loop will split/queue the remainder.
                            dl.cancel()

    def _merge(self):
        # In in-place mode there is no merge copy: segments were written directly
        # into the .uvi.part file. We just validate coverage and rename.
        self.status = "merging"
        self._notify_status()

        part_path = self._target_part_path()
        filepath = os.path.join(self.download_dir, self.filename)
        if os.path.exists(filepath):
            base, ext = os.path.splitext(filepath)
            counter = 1
            while os.path.exists(f"{base} ({counter}){ext}"):
                counter += 1
            filepath = f"{base} ({counter}){ext}"

        try:
            parts = []
            for seg in self.segments:
                if seg.superseded:
                    continue
                parts.append((seg.start, seg.end))
            parts.sort(key=lambda p: p[0])

            expected_start = 0
            for start, end in parts:
                if start != expected_start:
                    raise RuntimeError(f"Segment coverage gap/overlap at byte {expected_start} (got {start})")
                expected_start = end + 1
            if self.total_size and expected_start != self.total_size:
                raise RuntimeError("Segment coverage does not match file size")

            if not os.path.exists(part_path):
                raise RuntimeError(f"Missing download file: {part_path}")

            os.replace(part_path, filepath)

            self.filename = os.path.basename(filepath)
            self.status = "completed"
            self.progress = 100.0
            self._remove_state()
            self._notify_status()

        except CancelledError:
            self.status = "cancelled"
            self._notify_status()
        except Exception as e:
            self.status = "error"
            self.error_msg = f"Finalize failed: {e}"
            self._notify_status()

    def pause(self):
        if self.status in ("completed", "cancelled", "error"):
            return
        self._paused = True
        self.status = "paused"
        for dl in list(self._segment_downloaders):
            try:
                dl.cancel()
            except Exception:
                pass
        self.save_state()
        self._notify_status()

    def resume(self):
        if self.status != "paused":
            return
        self._cancelled = False
        self._paused = False
        self.status = "resuming"
        self._notify_status()
        threading.Thread(target=self._resume_download, daemon=True).start()

    def _resume_download(self):
        try:
            if not self.total_size or not self.segments:
                # No resumable layout; restart cleanly.
                self.start()
                return
            # Resume with existing segment layout/progress.
            self._download_segments(resume=True)
            if self.status not in ("paused", "cancelled", "error", "completed"):
                # _download_segments handles merge/error; nothing else to do.
                pass
        except CancelledError:
            self.status = "cancelled"
            self._notify_status()
        except Exception as e:
            if not self._cancelled:
                self.status = "error"
                self.error_msg = str(e)
                self._notify_status()

    def cancel(self):
        if self.status in ("completed", "cancelled"):
            return
        self._cancelled = True
        self.status = "cancelled"
        for dl in list(self._segment_downloaders):
            try:
                dl.cancel()
            except Exception:
                pass
        self._remove_state()
        self._notify_status()
        # Defer cleanup slightly to avoid racing active writers.
        threading.Thread(target=self._cleanup_delayed, daemon=True).start()

    def _cleanup_delayed(self):
        time.sleep(0.5)
        self._cleanup()

    def set_speed_limit(self, bytes_per_sec):
        self.speed_limit = bytes_per_sec
        self._limiter.set_speed(bytes_per_sec)

    def _cleanup(self):
        path = self._target_part_path() if self.filename else None
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass
        # Legacy cleanup (old per-segment temp dir mode)
        if self.temp_dir and os.path.exists(self.temp_dir) and os.path.isdir(self.temp_dir):
            import shutil
            shutil.rmtree(self.temp_dir, ignore_errors=True)

    def save_state(self):
        data = self.to_dict()
        data["_segment_progress"] = {
            str(s.id): s.downloaded for s in self.segments
        }
        data["_segments_meta"] = [
            {"id": s.id, "start": s.start, "end": s.end, "downloaded": s.downloaded,
             "completed": s.completed, "superseded": s.superseded}
            for s in self.segments
        ]
        try:
            os.makedirs(os.path.dirname(self.STATE_FILE), exist_ok=True)
            existing = {}
            if os.path.exists(self.STATE_FILE):
                with open(self.STATE_FILE) as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    existing = loaded
            if self.status in ("completed", "cancelled"):
                existing.pop(self.url, None)
            else:
                existing[self.url] = data
            tmp = self.STATE_FILE + ".tmp"
            with open(tmp, "w") as f:
                json.dump(existing, f, indent=2)
            os.replace(tmp, self.STATE_FILE)
        except Exception:
            pass

    def _remove_state(self):
        try:
            if not os.path.exists(self.STATE_FILE):
                return
            with open(self.STATE_FILE) as f:
                loaded = json.load(f)
            if not isinstance(loaded, dict) or self.url not in loaded:
                return
            loaded.pop(self.url, None)
            tmp = self.STATE_FILE + ".tmp"
            with open(tmp, "w") as f:
                json.dump(loaded, f, indent=2)
            os.replace(tmp, self.STATE_FILE)
        except Exception:
            pass

    def _notify_status(self):
        if self._status_callback:
            self._status_callback(self)

    def _sanitize(self, name):
        invalid = '<>:"/\\|?*'
        for ch in invalid:
            name = name.replace(ch, "_")
        return name.strip() or "download"

    def _guess_filename(self):
        try:
            resp = self.session().head(self.url, timeout=10, allow_redirects=True)
            cd = resp.headers.get("Content-Disposition", "")
            import re
            match = re.search(r'filename\*?=(?:UTF-8\'\')?["\']?([^"\';]+)', cd)
            if match:
                return unquote(match.group(1))
        except Exception:
            pass
        return unquote(self.url.split("/")[-1].split("?")[0])

    def to_dict(self):
        return {
            "url": self.url,
            "filename": self.filename,
            "download_dir": self.download_dir,
            "segments": self.segment_count,
            "total_size": self.total_size,
            "downloaded": self.downloaded,
            "status": self.status,
            "progress": self.progress,
            "priority": self.priority,
            "speed_limit": self.speed_limit,
            "error_msg": self.error_msg,
        }
