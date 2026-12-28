import json
import os
import time
import threading
from pathlib import Path

from core.ffmpeg import ffmpeg_path
from utils.paths import CONFIG_DIR, settings_file

try:
    import yt_dlp
    _YTDL_AVAILABLE = True
except ImportError:
    _YTDL_AVAILABLE = False

_FFMPEG_PATH = ffmpeg_path()


class MediaDownloadTask:
    STATE_FILE = str(CONFIG_DIR / "state_media.json")

    def __init__(self, url, format_spec, filename=None, download_dir=None,
                 speed_limit=0, priority=1, thumbnail_url="", playlist=False,
                 playlist_items=""):
        self.url = url
        self.format_spec = format_spec
        self._custom_filename = filename
        self.download_dir = download_dir or str(Path.home() / "Downloads" / "UVI")
        self.speed_limit = speed_limit
        self.priority = priority
        self.thumbnail_url = thumbnail_url
        self.playlist = playlist
        self.playlist_items = playlist_items

        self.status = "idle"
        self.error_msg = ""
        self.filename = filename or ""
        self.total_size = 0
        self.downloaded = 0
        self.speed = 0.0
        self.eta = -1
        self.progress = 0.0

        self._paused = False
        self._cancelled = False
        self._lock = threading.Lock()
        self._callback = None
        self._status_callback = None
        self._ydl = None
        self._playlist_index = 0
        self._playlist_count = 0

    def set_callback(self, cb):
        self._callback = cb

    def set_status_callback(self, cb):
        self._status_callback = cb

    def start(self):
        if not _YTDL_AVAILABLE:
            self.status = "error"
            self.error_msg = "yt-dlp is not installed"
            self._notify()
            return

        self._paused = False
        self._cancelled = False
        self._run()

    def _run(self):
        print(f"[MediaDL] Starting download: {self.url[:60]}...")
        self.status = "connecting"
        self._notify()
        os.makedirs(self.download_dir, exist_ok=True)

        rate_limit = None
        if self.speed_limit > 0:
            rate_limit = f"{self.speed_limit / 1024:.0f}K"

        fmt = self.format_spec

        print(f"[MediaDL] Format spec: {fmt}")

        if self.playlist:
            outtmpl = os.path.join(
                self.download_dir,
                "%(playlist_title|Playlist)s",
                "%(playlist_index)02d - %(title)s.%(ext)s",
            )
        elif self._custom_filename:
            base, ext = os.path.splitext(self._custom_filename)
            outtmpl = os.path.join(self.download_dir, f"{base}.%(ext)s")
        else:
            outtmpl = os.path.join(self.download_dir, "%(title)s.%(ext)s")

        opts = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": not self.playlist,
            "format": fmt,
            "outtmpl": outtmpl,
            "ratelimit": rate_limit,
            "progress_hooks": [self._progress_hook],
            "socket_timeout": 30,
            "retries": 10,
            "fragment_retries": 10,
            "file_access_retries": 5,
            "concurrent_fragment_downloads": 8,
            "buffersize": 1024 * 64,
            "http_chunk_size": 10 * 1024 * 1024,
            "continuedl": True,
            "nooverwrites": False,
            "restrictfilenames": True,
            "merge_output_format": "mp4",
            "ffmpeg_location": _FFMPEG_PATH or "ffmpeg",
        }

        # Optional site auth (helps with YouTube "confirm you're not a bot" etc.)
        try:
            with open(settings_file()) as f:
                _s = json.load(f)
        except Exception:
            _s = {}
        cookiefile = (_s.get("yt_cookies_file") or "").strip()
        cookies_from_browser = (_s.get("yt_cookies_from_browser") or "").strip()
        if cookiefile:
            opts["cookiefile"] = cookiefile
        if cookies_from_browser:
            opts["cookiesfrombrowser"] = (cookies_from_browser,)

        # JS runtime for YouTube n-challenge/EJS (node/deno/bun).
        import shutil
        for _rt in ("node", "deno", "bun", "nodejs"):
            if shutil.which(_rt):
                opts["js_runtimes"] = {("node" if _rt == "nodejs" else _rt): {}}
                break

        if self.playlist:
            opts["ignoreerrors"] = True
            if self.playlist_items:
                opts["playlist_items"] = self.playlist_items

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                self._ydl = ydl
                ydl.download([self.url])

            if self._cancelled:
                return

            self.status = "completed"
            self.progress = 100.0

        except Exception as e:
            if self._cancelled:
                self._remove_state()
                return
            if self._paused:
                self.status = "paused"
                self.save_state()
            else:
                self.status = "error"
                self.error_msg = str(e)
                self.save_state()

        if self.status == "completed":
            self._remove_state()
        self._notify()

    def _progress_hook(self, d):
        if self._cancelled:
            raise Exception("Cancelled")

        while self._paused and not self._cancelled:
            time.sleep(0.2)
            if self._cancelled:
                raise Exception("Cancelled")

        status = d.get("status", "")

        if self.playlist:
            pi = d.get("playlist_index", 0)
            pc = d.get("playlist_count", 0)
            if pc:
                self._playlist_index = pi
                self._playlist_count = pc

        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes", 0)
            speed = d.get("speed", 0) or 0
            eta = d.get("eta", -1) or -1
            filename = os.path.basename(d.get("filename", ""))

            with self._lock:
                self.downloaded = downloaded
                self.total_size = total
                self.speed = speed
                self.eta = eta
                if total > 0:
                    video_progress = downloaded / total
                    if self.playlist and self._playlist_count:
                        overall = (self._playlist_index - 1 + video_progress) / self._playlist_count
                        self.progress = overall * 100
                    else:
                        self.progress = video_progress * 100
                if filename:
                    self.filename = filename

            self.status = "downloading"

        elif status == "finished":
            self.status = "merging"
            if self.playlist and self._playlist_count:
                with self._lock:
                    self.progress = (self._playlist_index / self._playlist_count) * 100

        self._notify()

    def pause(self):
        self._paused = True
        self.status = "paused"
        self.save_state()
        self._notify()

    def resume(self):
        if self.status == "paused":
            self._paused = False
            self.status = "resuming"
            self._notify()
            self.status = "downloading"

    def cancel(self):
        self._cancelled = True
        self.status = "cancelled"
        self._remove_state()
        self._notify()

    def set_speed_limit(self, bytes_per_sec):
        self.speed_limit = bytes_per_sec

    def _notify(self):
        if self._callback:
            self._callback(self)
        if self._status_callback:
            self._status_callback(self)

    def save_state(self):
        data = self.to_dict()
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

    def to_dict(self):
        return {
            "url": self.url,
            "filename": self.filename,
            "download_dir": self.download_dir,
            "format_spec": self.format_spec,
            "total_size": self.total_size,
            "downloaded": self.downloaded,
            "status": self.status,
            "progress": self.progress,
            "priority": self.priority,
            "speed_limit": self.speed_limit,
            "error_msg": self.error_msg,
            "_media": True,
            "thumbnail_url": self.thumbnail_url,
            "playlist": self.playlist,
            "playlist_items": self.playlist_items,
        }
