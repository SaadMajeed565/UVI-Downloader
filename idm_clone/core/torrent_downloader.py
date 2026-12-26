import json
import os
import time
import threading
from pathlib import Path

import libtorrent as lt

from utils.paths import CONFIG_DIR

_SHARED_SESSION = None
_SHARED_SESSION_LOCK = threading.Lock()


def _shared_session(proxy=None):
    global _SHARED_SESSION
    with _SHARED_SESSION_LOCK:
        if _SHARED_SESSION is None:
            ses = lt.session()
            try:
                ses.listen_on(6881, 6891)
            except Exception:
                ses.listen_on(0, 0)
            p = lt.settings_pack()
            p.active_downloads = 8
            p.active_limit = 32
            p.connections_limit = 500
            # Reasonable defaults for better throughput.
            p.enable_dht = True
            p.enable_lsd = True
            p.enable_upnp = True
            p.enable_natpmp = True
            ses.apply_settings(p)
            _SHARED_SESSION = ses
        # Apply proxy updates best-effort.
        if proxy and proxy.enabled:
            try:
                p = lt.settings_pack()
                p.proxy_hostname = proxy.host
                p.proxy_port = int(proxy.port)
                p.proxy_username = proxy.username or ""
                p.proxy_password = proxy.password or ""
                if proxy.protocol == "socks5":
                    p.proxy_type = lt.proxy_type.socks5
                elif proxy.protocol == "socks4":
                    p.proxy_type = lt.proxy_type.socks4
                elif proxy.protocol == "http":
                    p.proxy_type = lt.proxy_type.http
                else:
                    p.proxy_type = lt.proxy_type.none
                _SHARED_SESSION.apply_settings(p)
            except Exception:
                pass
        return _SHARED_SESSION


class TorrentDownloadTask:
    STATE_FILE = str(CONFIG_DIR / "state_torrent.json")

    def __init__(self, url=None, torrent_data=None, download_dir=None,
                 speed_limit=0, priority=1, sequential=False,
                 files_to_download=None, stop_ratio=0, proxy=None):
        self.url = url
        self.torrent_data = torrent_data
        self.download_dir = download_dir or str(Path.home() / "Downloads" / "UVI")
        self.speed_limit = speed_limit
        self.priority = priority
        self.sequential = sequential
        self.files_to_download = files_to_download
        self.stop_ratio = stop_ratio
        self.proxy = proxy

        self.status = "idle"
        self.error_msg = ""
        self.filename = ""
        self.total_size = 0
        self.downloaded = 0
        self.uploaded = 0
        self.speed = 0.0
        self.upload_speed = 0.0
        self.eta = -1
        self.progress = 0.0
        self.seeds = 0
        self.peers = 0
        self.num_files = 1
        self.info_hash = ""

        self._paused = False
        self._cancelled = False
        self._lock = threading.Lock()
        self._callback = None
        self._status_callback = None
        self._ses = None
        self._handle = None
        self._monitor_thread = None
        self._started = False

    def set_callback(self, cb):
        self._callback = cb

    def set_status_callback(self, cb):
        self._status_callback = cb

    def start(self):
        if self._started:
            return
        # If we already have an active session/handle (paused after being started),
        # just unpause instead of creating a new session.
        if self._ses is not None and self._handle is not None:
            self._paused = False
            self._cancelled = False
            self.status = "downloading"
            self._notify()
            return
        self._started = True
        self._paused = False
        self._cancelled = False
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            self._ses = _shared_session(self.proxy)

            os.makedirs(self.download_dir, exist_ok=True)

            atp = lt.add_torrent_params()
            atp.save_path = self.download_dir

            if self.url and self.url.startswith("magnet:"):
                atp.url = self.url
                self.filename = "Magnet Link"
            elif self.torrent_data:
                atp.ti = lt.torrent_info(lt.bdecode(self.torrent_data))
                self.filename = atp.ti.name()
            elif self.url and self.url.endswith(".torrent"):
                import requests as req
                resp = req.get(self.url, timeout=30)
                resp.raise_for_status()
                atp.ti = lt.torrent_info(lt.bdecode(resp.content))
                self.filename = atp.ti.name()
            else:
                self.status = "error"
                self.error_msg = "No valid torrent source provided"
                self._notify()
                return

            self.status = "connecting"
            self._notify()

            self._handle = self._ses.add_torrent(atp)
            if self.speed_limit and self.speed_limit > 0:
                try:
                    self._handle.set_download_limit(int(self.speed_limit))
                    self._handle.set_upload_limit(int(self.speed_limit))
                except Exception:
                    pass

            self._monitor_thread = threading.Thread(
                target=self._monitor, daemon=True
            )
            self._monitor_thread.start()

        except Exception as e:
            self.status = "error"
            self.error_msg = str(e)
            self.save_state()
            self._notify()

    def _monitor(self):
        metadata_printed = False
        try:
            while not self._cancelled:
                try:
                    s = self._handle.status()
                except Exception:
                    break

                if not metadata_printed and s.has_metadata:
                    metadata_printed = True
                    ti = self._handle.torrent_file()
                    self.filename = ti.name()
                    self.num_files = ti.num_files()
                    self.info_hash = str(ti.info_hash())
                    if self.sequential:
                        self._handle.set_sequential_download(True)
                    if self.files_to_download is not None:
                        for i in range(ti.num_files()):
                            prio = 1 if i in self.files_to_download else 0
                            self._handle.file_priority(i, prio)

                if self._paused:
                    try:
                        self._handle.pause()
                    except Exception:
                        pass
                    with self._lock:
                        self.status = "paused"
                        self.speed = 0.0
                        self.upload_speed = 0.0
                    self._notify()
                    time.sleep(0.5)
                    continue

                if self._handle and self._handle.is_paused():
                    try:
                        self._handle.resume()
                    except Exception:
                        pass

                with self._lock:
                    self.downloaded = s.total_download
                    self.uploaded = s.total_upload
                    self.total_size = s.total_wanted
                    self.speed = s.download_rate
                    self.upload_speed = s.upload_rate
                    self.seeds = s.num_seeds
                    self.peers = s.num_peers
                    self.progress = s.progress * 100
                    if s.download_rate > 0:
                        remaining = s.total_wanted - s.total_download
                        self.eta = remaining / s.download_rate
                    else:
                        self.eta = -1
                    self.status = "downloading" if s.progress < 1.0 else "completed"

                self._notify()

                if s.progress >= 1.0:
                    if self.stop_ratio > 0 and self.stop_ratio <= 1.0:
                        if s.all_time_upload >= s.total_download * self.stop_ratio:
                            self.cancel()
                            break
                    self.status = "completed"
                    self._remove_state()
                    self._notify()
                    break

                time.sleep(1)
        finally:
            self._started = False

    def pause(self):
        self._paused = True
        self.status = "paused"
        self.save_state()
        self._notify()

    def resume(self):
        if self.status != "paused":
            return
        self._paused = False
        self.status = "downloading"
        if not self._started and self._ses is None:
            self.start()
            return
        if self._handle:
            try:
                self._handle.resume()
            except Exception:
                pass
        self._notify()

    def cancel(self):
        self._cancelled = True
        self.status = "cancelled"
        if self._ses and self._handle:
            try:
                self._ses.remove_torrent(self._handle)
            except Exception:
                pass
        self._remove_state()
        self._notify()

    def set_speed_limit(self, bytes_per_sec):
        self.speed_limit = bytes_per_sec
        if self._handle:
            try:
                self._handle.set_download_limit(int(bytes_per_sec))
                self._handle.set_upload_limit(int(bytes_per_sec))
            except Exception:
                pass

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
                existing.pop(self.url or self.info_hash or self.filename, None)
            else:
                key = self.url or self.info_hash or self.filename or str(time.time())
                existing[key] = data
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
            if not isinstance(loaded, dict):
                return
            key = self.url or self.info_hash or self.filename
            if key and key in loaded:
                loaded.pop(key, None)
                tmp = self.STATE_FILE + ".tmp"
                with open(tmp, "w") as f:
                    json.dump(loaded, f, indent=2)
                os.replace(tmp, self.STATE_FILE)
        except Exception:
            pass

    def to_dict(self):
        return {
            "url": self.url or "",
            "filename": self.filename,
            "download_dir": self.download_dir,
            "total_size": self.total_size,
            "downloaded": self.downloaded,
            "uploaded": self.uploaded,
            "status": self.status,
            "progress": self.progress,
            "priority": self.priority,
            "speed_limit": self.speed_limit,
            "error_msg": self.error_msg,
            "seeds": self.seeds,
            "peers": self.peers,
            "num_files": self.num_files,
            "info_hash": self.info_hash,
            "sequential": self.sequential,
            "stop_ratio": self.stop_ratio,
            "_torrent": True,
        }

    def _notify(self):
        if self._callback:
            self._callback(self)
        if self._status_callback:
            self._status_callback(self)
