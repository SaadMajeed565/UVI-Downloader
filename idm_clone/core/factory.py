"""Single place where a task spec becomes a concrete task object.

The pre-rewrite restore path in ui/app.py built a plain `DownloadTask` for
entries flagged `_media`, so resumed media downloads silently became raw HTTP
downloads (and `variable` could be referenced unbound when neither branch
matched). Add and restore now both go through `make_task`, so the two cannot
drift apart again.
"""

import os

from core.engine import DownloadTask
from core.media_downloader import MediaDownloadTask
from core.torrent_downloader import TorrentDownloadTask

__all__ = ["make_task", "task_from_state", "TASK_KINDS"]

TASK_KINDS = ("direct", "media", "torrent")


def make_task(spec, settings, proxy=None):
    """Build a task from a spec dict.

    `spec` needs `url`; `kind` (or the `_media` / `_torrent` flags) selects the
    engine. Missing keys fall back to `settings`, so callers can pass a partial
    dict such as a restored state entry.
    """
    kind = spec.get("kind")
    if kind is None:
        if spec.get("_torrent"):
            kind = "torrent"
        elif spec.get("_media"):
            kind = "media"
        else:
            kind = "direct"

    if kind not in TASK_KINDS:
        raise ValueError(f"unknown task kind: {kind!r}")

    url = spec.get("url") or ""
    if not url:
        return None

    download_dir = spec.get("download_dir") or settings.get("download_dir")
    speed_limit = int(spec.get("speed_limit") or 0)
    priority = int(spec.get("priority", 1) or 1)
    filename = spec.get("filename") or None

    if kind == "torrent":
        task = TorrentDownloadTask(
            url=url,
            download_dir=download_dir,
            speed_limit=speed_limit,
            priority=priority,
            sequential=bool(spec.get("sequential", False)),
            stop_ratio=float(spec.get("stop_ratio") or 0.0),
            proxy=proxy,
        )
    elif kind == "media":
        task = MediaDownloadTask(
            url=url,
            format_spec=spec.get("format_spec") or "bestvideo+bestaudio/best",
            filename=filename,
            download_dir=download_dir,
            speed_limit=speed_limit,
            priority=priority,
            thumbnail_url=spec.get("thumbnail_url") or "",
            playlist=bool(spec.get("playlist", False)),
            playlist_items=spec.get("playlist_items") or "",
        )
    else:
        task = DownloadTask(
            url=url,
            filename=filename,
            download_dir=download_dir,
            segments=int(spec.get("segments") or settings.get("segments", 4)),
            speed_limit=speed_limit,
            priority=priority,
            proxy=proxy,
        )

    # Restore bookkeeping fields that the engines do not re-derive.
    for attr in ("total_size", "downloaded", "uploaded", "seeds", "peers",
                 "num_files", "info_hash", "error_msg"):
        if attr in spec and spec[attr] is not None:
            try:
                setattr(task, attr, spec[attr])
            except Exception:
                pass

    # Restore direct-download segment layout so a resumed task can continue.
    if kind == "direct" and spec.get("_segments_meta"):
        try:
            from core.segment import Segment
            segs = []
            for m in spec.get("_segments_meta", []):
                segs.append(Segment(
                    id=int(m["id"]),
                    start=int(m["start"]),
                    end=int(m["end"]),
                    downloaded=int(m.get("downloaded", 0)),
                    completed=bool(m.get("completed", False)),
                    superseded=bool(m.get("superseded", False)),
                ))
            if segs:
                task.segments = segs
                # Ensure temp_dir matches expected location for resume.
                safe_name = task._sanitize(task.filename or "")
                task.temp_dir = os.path.join(task.download_dir, safe_name + ".parts")
        except Exception:
            pass

    if spec.get("status") and spec["status"] != "idle":
        task.status = spec["status"]
    if getattr(task, "total_size", 0):
        task.progress = min(100.0, (task.downloaded / max(task.total_size, 1)) * 100)

    return task


def task_from_state(entry, settings, proxy=None):
    """Restore one persisted entry. Returns None for unusable rows."""
    try:
        return make_task(entry, settings, proxy)
    except Exception:
        return None
