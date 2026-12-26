import os
import re
import subprocess
import platform
from datetime import datetime


def format_size(bytes_val):
    if bytes_val <= 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    i = 0
    size = float(bytes_val)
    while size >= 1024 and i < len(units) - 1:
        size /= 1024
        i += 1
    return f"{size:.2f} {units[i]}"


def format_speed(bytes_per_sec):
    if bytes_per_sec <= 0:
        return "0 B/s"
    return format_size(bytes_per_sec) + "/s"


def format_speed_compact(bytes_per_sec):
    """Short rate like '2.4M' or '176K', for the two-rate torrent column."""
    if bytes_per_sec <= 0:
        return "0"
    units = ["B", "K", "M", "G", "T"]
    i = 0
    size = float(bytes_per_sec)
    while size >= 1024 and i < len(units) - 1:
        size /= 1024
        i += 1
    digits = 0 if i == 0 or size >= 100 else 1
    return f"{size:.{digits}f}{units[i]}"


def format_eta(seconds):
    if seconds < 0:
        return "--:--:--"
    if seconds >= 86400:
        days = int(seconds // 86400)
        hours = int((seconds % 86400) // 3600)
        return f"{days}d {hours:02d}h"
    return f"{int(seconds // 3600):02d}:{int((seconds % 3600) // 60):02d}:{int(seconds % 60):02d}"


def format_time_ago(timestamp_str):
    try:
        dt = datetime.strptime(timestamp_str, "%Y-%m-%d %H:%M:%S")
        diff = datetime.now() - dt
        secs = diff.total_seconds()
        if secs < 60:
            return "just now"
        if secs < 3600:
            return f"{int(secs // 60)}m ago"
        if secs < 86400:
            return f"{int(secs // 3600)}h ago"
        if secs < 2592000:
            return f"{int(secs // 86400)}d ago"
        return dt.strftime("%b %d")
    except Exception:
        return timestamp_str or ""


def sanitize_filename(name):
    name = name.strip()
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    name = re.sub(r'\s+', " ", name)
    return name or "download"


def timestamp_now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def open_file(path):
    if not os.path.exists(path):
        return
    system = platform.system()
    try:
        if system == "Darwin":
            subprocess.Popen(["open", path])
        elif system == "Linux":
            subprocess.Popen(["xdg-open", path])
        else:
            os.startfile(path)
    except Exception:
        pass


def open_folder(path):
    if not os.path.exists(path):
        return
    system = platform.system()
    folder = os.path.dirname(path) if not os.path.isdir(path) else path
    try:
        if system == "Darwin":
            subprocess.Popen(["open", "-R", path])
        elif system == "Linux":
            subprocess.Popen(["xdg-open", folder])
        else:
            subprocess.Popen(["explorer", "/select,", path])
    except Exception:
        pass


def truncate_text(text, max_len=40):
    if len(text) <= max_len:
        return text
    half = max_len // 2 - 2
    return text[:half] + "..." + text[-half:]
