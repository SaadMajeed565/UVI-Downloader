import json
import sys

from core.ffmpeg import available as _ffmpeg_available
from utils.paths import settings_file

_log = lambda msg: print(f"[media_detector] {msg}", file=sys.stderr, flush=True)

_YTDL_AVAILABLE = False
try:
    import yt_dlp
    _YTDL_AVAILABLE = True
except ImportError:
    pass

_FFMPEG_AVAILABLE = _ffmpeg_available()


def _js_runtime_opts():
    """Enable JS runtime for YouTube n-challenge solving when available."""
    import shutil
    for name in ("node", "deno", "bun", "nodejs"):
        if shutil.which(name):
            # yt-dlp Python API expects {runtime_name: {config}}
            runtime = "node" if name == "nodejs" else name
            return {"js_runtimes": {runtime: {}}}
    return {}


def _yt_auth_opts():
    """Optional YouTube/site auth settings from app config."""
    try:
        with open(settings_file()) as f:
            settings = json.load(f)
    except Exception:
        return {}
    opts = {}
    cookiefile = (settings.get("yt_cookies_file") or "").strip()
    cookies_from_browser = (settings.get("yt_cookies_from_browser") or "").strip()
    if cookiefile:
        opts["cookiefile"] = cookiefile
    if cookies_from_browser:
        # yt-dlp accepts BROWSER[:PROFILE]
        opts["cookiesfrombrowser"] = (cookies_from_browser,)
    opts.update(_js_runtime_opts())
    return opts


def is_available():
    return _YTDL_AVAILABLE


def extract_info(url, timeout=30):
    if not _YTDL_AVAILABLE:
        return None

    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "socket_timeout": timeout,
        "noplaylist": False,
    }
    opts.update(_yt_auth_opts())

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
            return info
    except Exception as exc:
        _log(f"extract_info failed: {exc}")
        return None


def extract_formats(url, timeout=30):
    if not _YTDL_AVAILABLE:
        return None, "yt-dlp is not available"

    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": timeout,
    }
    opts.update(_yt_auth_opts())

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
            return info, None
    except Exception as e:
        _log(f"extract_formats failed: {e}")
        return None, str(e)


def detect_media_type(url):
    """
    Quickly detect whether a URL is a playlist, single video, or both.
    Returns a dict with keys:
      type: 'single', 'playlist', 'both', or None
      video: single video info dict (if applicable)
      playlist: playlist info dict (if applicable)
    """
    if not _YTDL_AVAILABLE:
        return {"type": None}

    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "playlist_items": "1:1",
        "socket_timeout": 15,
    }
    opts.update(_yt_auth_opts())

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        _log(f"detect_media_type failed: {exc}")
        return {"type": None, "error": str(exc)}

    if not info:
        return {"type": None}

    pid = info.get("playlist_id") or info.get("id", "")
    if pid.startswith("RD"):
        return {"type": "single", "video": info}

    if info.get("_type") == "playlist":
        return {"type": "playlist", "playlist": {
            "title": info.get("title", "Playlist"),
            "count": info.get("playlist_count", 0),
            "id": info.get("id", ""),
            "thumbnail": info.get("thumbnail", ""),
        }}

    playlist_ctx = None
    if info.get("playlist_id"):
        playlist_ctx = {
            "title": info.get("playlist_title", "Playlist"),
            "count": info.get("playlist_count", 0),
            "id": info.get("playlist_id", ""),
        }

    if playlist_ctx:
        return {"type": "both", "video": info, "playlist": playlist_ctx}

    return {"type": "single", "video": info}


_PLAYLIST_CACHE = {}
_PLAYLIST_EXHAUSTED = set()

def extract_playlist_batch(url, start=1, end=50, on_batch=None):
    """Fetch a batch of playlist entries via yt-dlp subprocess (streaming)."""
    ckey = url
    cached = _PLAYLIST_CACHE.get(ckey)
    if cached is not None and len(cached) >= start:
        batch = cached[start - 1:end]
        return batch if batch else None
    if ckey in _PLAYLIST_EXHAUSTED:
        return None

    _log(f"extracting playlist batch [{start}, {end}] via yt-dlp")
    entries = _extract_batch_via_ytdlp(url, end, on_batch=on_batch)

    if entries:
        _PLAYLIST_CACHE[ckey] = entries
        if len(entries) < end:
            _PLAYLIST_EXHAUSTED.add(ckey)
    else:
        _PLAYLIST_EXHAUSTED.add(ckey)

    batch = entries[start - 1:end] if len(entries) >= start else []
    return batch if batch else None


def _extract_batch_via_ytdlp(url, end, on_batch=None):
    _log(f"yt-dlp subprocess: --playlist-end {end}")
    import os
    import subprocess

    # Use the same Python/yt-dlp installation as the running app. Using the
    # bare `yt-dlp` binary picks up whatever is on PATH (often an older system
    # copy) which causes version mismatch/breakage after yt-dlp updates.
    cmd = [
        sys.executable, "-m", "yt_dlp",
        "--flat-playlist", "--quiet", "--no-warnings",
        "--ignore-errors", "--no-download",
        "--playlist-end", str(end),
    ]
    # Auth options (cookies) for YouTube/other sites when needed.
    try:
        with open(settings_file()) as f:
            _s = json.load(f)
    except Exception:
        _s = {}
    cookiefile = (_s.get("yt_cookies_file") or "").strip()
    cookies_from_browser = (_s.get("yt_cookies_from_browser") or "").strip()
    if cookiefile:
        cmd += ["--cookies", cookiefile]
    if cookies_from_browser:
        cmd += ["--cookies-from-browser", cookies_from_browser]
    # JS runtime helps YouTube extraction (n challenge / EJS).
    import shutil
    for _rt in ("node", "deno", "bun", "nodejs"):
        if shutil.which(_rt):
            cmd += ["--js-runtimes", "node" if _rt == "nodejs" else _rt]
            break
    cmd += [
        "--print", "%(id)s|%(title)s|%(duration)s|%(webpage_url)s|%(thumbnail)s",
        url,
    ]
    env = os.environ.copy()
    # Prevent third-party yt-dlp plugins from changing output/behavior.
    env.setdefault("YTDLP_NO_PLUGINS", "1")

    entries = []
    batch = []
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=env,
        )
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            parts = line.split("|")
            # Expected: id, title, duration, webpage_url, thumbnail (title may be empty)
            vid = (parts[0] if len(parts) > 0 else "").strip()
            title = (parts[1] if len(parts) > 1 else "").strip()
            duration_raw = (parts[2] if len(parts) > 2 else "").strip()
            page_url = (parts[3] if len(parts) > 3 else "").strip()
            thumb = (parts[4] if len(parts) > 4 else "").strip()
            if not vid:
                continue
            try:
                duration = int(float(duration_raw)) if duration_raw and duration_raw != "NA" else 0
            except ValueError:
                duration = 0
            entry = {
                "id": vid,
                "title": title or vid,
                "url": page_url or f"https://www.youtube.com/watch?v={vid}",
                "duration": duration,
                "thumbnail": thumb or f"https://i.ytimg.com/vi/{vid}/default.jpg",
            }
            entries.append(entry)
            batch.append(entry)
            if len(batch) >= 5 and on_batch:
                on_batch(batch)
                batch = []
        _, stderr = proc.communicate(timeout=5)
        if proc.returncode != 0 and not entries:
            err = (stderr or "").strip()
            if err:
                _log(f"yt-dlp playlist probe failed: {err.splitlines()[-1]}")
    except Exception as exc:
        _log(f"yt-dlp playlist probe error: {exc}")
        return []
    if batch and on_batch:
        on_batch(batch)
    _log(f"yt-dlp returned {len(entries)} entries")
    return entries


def extract_playlist_entries(url, limit=100):
    """Legacy wrapper — fetches first `limit` entries."""
    return extract_playlist_batch(url, 1, limit)


def clear_playlist_cache():
    _PLAYLIST_CACHE.clear()
    _PLAYLIST_EXHAUSTED.clear()


def _num(value, default=0):
    """Coerce a yt-dlp numeric field to a sane non-negative number.

    Extractors occasionally hand back numeric strings, and a stray "1080"
    would otherwise raise TypeError in the size comparison below. Returns an
    int when the value is integral so labels never read "1080.0p".
    """
    if value is None or value == "":
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number or number in (float("inf"), float("-inf")):
        return default  # NaN / inf
    if number < 0:
        return default
    return int(number) if number.is_integer() else number


def _codec_name(value):
    """Normalise a codec field; anything blank means "not present"."""
    if not value or not isinstance(value, str):
        return "none"
    value = value.strip()
    return value or "none"


def build_format_list(info):
    if not info:
        return []

    formats = info.get("formats", [])
    if not formats:
        return []

    seen = {}

    for f in formats:
        f_id = f.get("format_id", "")
        ext = f.get("ext") or ""
        vcodec = _codec_name(f.get("vcodec"))
        acodec = _codec_name(f.get("acodec"))
        height = _num(f.get("height"))
        width = _num(f.get("width"))
        filesize = _num(f.get("filesize") or f.get("filesize_approx"))
        tbr = _num(f.get("tbr"))
        fps = _num(f.get("fps"))
        abr = _num(f.get("abr"))

        has_video = vcodec != "none"
        has_audio = acodec != "none"

        label = None
        if has_video and height <= 0:
            # A video codec with no usable dimensions (artwork, a stray
            # fragment) is not downloadable media. Falling through would
            # caption it as audio.
            continue
        elif has_video and has_audio:
            label = f"{height}p {ext} [{f_id}]"
        elif has_video and not has_audio:
            label = f"{height}p {ext} (video only) [{f_id}]"
        elif not has_video and has_audio:
            label = f"Audio {abr:.0f}k {ext} [{f_id}]"
        else:
            continue

        key = label
        if key not in seen or filesize > 0:
            seen[key] = {
                "format_id": f_id,
                "label": label,
                "ext": ext,
                "width": width,
                "height": height,
                "filesize": filesize,
                "tbr": tbr,
                "abr": abr,
                "fps": fps,
                "has_video": has_video,
                "has_audio": has_audio,
                "vcodec": vcodec,
                "acodec": acodec,
            }

    result = list(seen.values())

    def sort_key(f):
        priority = 0
        if f["has_video"] and f["has_audio"]:
            priority = 3
        elif f["has_video"]:
            priority = 2
        elif f["has_audio"]:
            priority = 1
        return (priority, f["height"], f["tbr"])

    result.sort(key=sort_key, reverse=True)
    return result


def build_preset_formats(info):
    formats = build_format_list(info)
    presets = []

    if not formats:
        return presets

    best_video_audio = None
    best_video_only = None
    best_audio = None

    for f in formats:
        if f["has_video"] and f["has_audio"]:
            if not best_video_audio or f["height"] > best_video_audio["height"]:
                best_video_audio = f
        elif f["has_video"] and not f["has_audio"]:
            if not best_video_only or f["height"] > best_video_only["height"]:
                best_video_only = f
        elif not f["has_video"] and f["has_audio"]:
            if not best_audio or f["tbr"] > best_audio["tbr"]:
                best_audio = f

    if best_video_audio:
        fmt = "bestvideo+bestaudio" if _FFMPEG_AVAILABLE else best_video_audio["format_id"]
        presets.append(("Best Video+Audio", fmt, best_video_audio))

    height_levels = [2160, 1440, 1080, 720, 480, 360]
    for h in height_levels:
        for f in formats:
            if f["has_video"] and f["has_audio"] and f["height"] == h:
                presets.append((f"{h}p (Video+Audio)", f["format_id"], f))
                break

    if best_video_only and _FFMPEG_AVAILABLE:
        presets.append(("Best Video Only (+best audio)", "bestvideo+bestaudio", best_video_only))

    for h in height_levels:
        for f in formats:
            if f["has_video"] and not f["has_audio"] and f["height"] == h:
                presets.append((f"{h}p Video Only", f["format_id"], f))
                break

    if best_audio:
        presets.append(("Best Audio Only", "bestaudio", best_audio))

    if formats:
        presets.append(("Audio MP3 (128k)", "bestaudio[ext=m4a]/bestaudio", formats[0]))
        presets.append(("Audio MP3 (320k)", "bestaudio[abr>256]/bestaudio", formats[0]))

    seen_labels = set()
    deduped = []
    for label, f_id, f_info in presets:
        if label not in seen_labels:
            seen_labels.add(label)
            deduped.append((label, f_id, f_info))

    return deduped


# --------------------------------------------------------------------------
# Full stream list (IDM-style quality picker)
# --------------------------------------------------------------------------

_QUALITY_TAGS = (
    (2160, "4K"),
    (1440, "2K"),
    (1080, "Full HD"),
    (720, "HD"),
    (576, "SD"),
    (480, "SD"),
    (360, "Low"),
)


def quality_tag(height):
    for minimum, tag in _QUALITY_TAGS:
        if height >= minimum:
            return tag
    return ""


def _short_codec(name):
    if not name or name == "none":
        return ""
    base = name.split(".")[0]
    return {
        "avc1": "H.264",
        "avc3": "H.264",
        "h264": "H.264",
        "x264": "H.264",
        "vp9": "VP9",
        "vp09": "VP9",
        "vp8": "VP8",
        "av01": "AV1",
        # Extractors report HEVC under several names, and a stream tagged
        # "h265" was previously unmapped, so it ranked as an unknown codec
        # below even VP8 and lost the recommended-quality comparison.
        "hev1": "HEVC",
        "hvc1": "HEVC",
        "h265": "HEVC",
        "hevc": "HEVC",
        "x265": "HEVC",
        "theora": "Theora",
        "mp4a": "AAC",
        "aac": "AAC",
        "opus": "Opus",
        "mp3": "MP3",
        "vorbis": "Vorbis",
        "flac": "FLAC",
        "ec-3": "E-AC3",
        "ac-3": "AC3",
    }.get(base.lower(), base.upper())


def _row_dimensions(f):
    width, height = f.get("width", 0) or 0, f.get("height", 0) or 0
    if width and height:
        return f"{width}x{height}"
    if height:
        return f"{height}p"
    return ""


def _is_video_stream(f):
    """A video track needs real dimensions.

    Some extractors report audio-only formats with a non-"none" vcodec (e.g.
    "opus"), so vcodec alone is not enough to mean "has video".
    """
    return bool(f.get("has_video")) and bool(f.get("height") or f.get("width"))


def build_stream_rows(info, include_audio=True, allow_video_only=None):
    """Every distinct stream, grouped like IDM's download list.

    build_preset_formats() collapses to one row per height, so 1080p60 and
    1080p30 become indistinguishable. This returns each real format instead:
    video+audio first, then video-only, then audio-only.

    Returns a list of dicts carrying everything the quality list delegate and
    _quality_spec() need.
    """
    formats = build_format_list(info)
    if not formats:
        return []

    if allow_video_only is None:
        # Without ffmpeg a video-only track cannot be merged, so offering it
        # would only produce a silent file.
        allow_video_only = bool(_FFMPEG_AVAILABLE)

    video_rows, audio_rows = [], []
    for f in formats:
        (video_rows if _is_video_stream(f) else audio_rows).append(f)

    combined = [f for f in video_rows if f["has_audio"]]
    video_only = [f for f in video_rows if not f["has_audio"]]

    def video_key(f):
        return (f["height"], f["fps"], f["tbr"])

    combined.sort(key=video_key, reverse=True)
    video_only.sort(key=video_key, reverse=True)
    audio_rows.sort(
        key=lambda f: (f.get("abr", 0) or 0, f.get("tbr", 0) or 0), reverse=True
    )

    best_audio_size = (audio_rows[0]["filesize"] if audio_rows else 0) or 0

    rows = []
    seen = set()

    def add(f, group, size, spec, kind):
        key = (kind, f["format_id"])
        if key in seen:
            return
        seen.add(key)

        height = f["height"]
        abr = f.get("abr", 0) or 0

        if kind == "audio":
            title = f"{abr:.0f} kbps" if abr else "Audio"
            tag = "Audio"
        else:
            title = f"{height}p"
            tag = quality_tag(height)

        details = []
        dims = _row_dimensions(f)
        if dims:
            details.append(dims)
        if kind != "audio" and f["fps"]:
            details.append(f"{round(f['fps'])} fps")
        if kind == "video_only":
            details.append("video only")
        vcodec = _short_codec(f["vcodec"]) if kind != "audio" else _short_codec(f["acodec"])
        if vcodec:
            details.append(vcodec)
        if f["ext"]:
            details.append(f["ext"].upper())

        rows.append({
            "group": group,
            "kind": kind,
            "title": title,
            "tag": tag,
            "details": "  \u00b7  ".join(details),
            "filesize": size,
            "spec": spec,
            "format_id": f["format_id"],
            "info": f,
            "has_video": _is_video_stream(f),
            "has_audio": bool(f["has_audio"]),
            "height": height,
            "fps": f["fps"],
            "codec": vcodec,
            "codec_key": vcodec.lower() if vcodec else "",
        })

    for f in combined:
        add(f, "video", f["filesize"], f["format_id"], "combined")

    if allow_video_only:
        for f in video_only:
            spec = f"{f['format_id']}+bestaudio"
            size = (f["filesize"] + best_audio_size) if f["filesize"] else 0
            add(f, "video", size, spec, "video_only")

    if include_audio:
        for f in audio_rows:
            add(f, "audio", f["filesize"], f["format_id"], "audio")

    return rows


STREAM_GROUPS = (
    ("video", "Video"),
    ("audio", "Audio only"),
)

# Codecs ordered by how widely they play: H.264/AAC is the baseline that runs
# everywhere, so the recommended filter prefers it over newer codecs even when
# a newer one would look "better" on paper.
CODEC_COMPATIBILITY = ("h.264", "vp9", "av1", "hevc", "vp8", "theora")

# Sentinel values for the codec dropdown.
CODEC_RECOMMENDED = "recommended"
CODEC_ALL = "all"


def _compat_rank(codec_key):
    try:
        return CODEC_COMPATIBILITY.index(codec_key)
    except ValueError:
        return len(CODEC_COMPATIBILITY)


def video_codec_choices(rows):
    """Codec keys available in the video rows, most compatible first.

    The dropdown is built from what the video actually offers, so a site with
    only H.264 never shows an empty VP9 option.
    """
    seen = []
    for row in rows or ():
        if row.get("kind") == "audio":
            continue
        key = row.get("codec_key") or ""
        if key and key not in seen:
            seen.append(key)
    seen.sort(key=_compat_rank)
    return seen


def _recommended_video_rows(rows):
    """One row per resolution, favouring the most compatible codec.

    Dedupes by height so 1080p60 and 1080p30 never both appear, and among the
    codecs offering that height picks the widest-supported one, then the
    highest frame rate. Lower is better, so the winner is the minimum key.
    """
    best_by_height = {}
    for row in rows:
        if row.get("kind") == "audio":
            continue
        height = row.get("height") or 0
        key = (_compat_rank(row.get("codec_key") or ""),
               -(row.get("fps") or 0),
               -(row.get("filesize") or 0))
        current = best_by_height.get(height)
        if current is None or key < current[0]:
            best_by_height[height] = (key, row)
    return [row for _key, row in best_by_height.values()]


def filter_stream_rows(rows, codec=CODEC_RECOMMENDED):
    """Apply the codec dropdown to build_stream_rows() output.

    Audio rows always pass through untouched: every track is listed with its
    own codec because a given download only ever needs one audio format, and
    the video codec says nothing about which audio is wanted.

    - CODEC_RECOMMENDED: one row per resolution, most compatible codec.
    - CODEC_ALL: every stream, all variants.
    - anything else: every variant of that video codec, plus all audio.
    """
    rows = list(rows or ())
    if not rows or codec == CODEC_ALL:
        return rows

    audio = [r for r in rows if r.get("kind") == "audio"]
    video = [r for r in rows if r.get("kind") != "audio"]

    if codec == CODEC_RECOMMENDED:
        video = _recommended_video_rows(video)
    else:
        key = (codec or "").lower()
        video = [r for r in video if (r.get("codec_key") or "") == key]

    # Keep the original ordering so the list stays best-first per group.
    kept = {id(r) for r in video} | {id(r) for r in audio}
    return [r for r in rows if id(r) in kept]
