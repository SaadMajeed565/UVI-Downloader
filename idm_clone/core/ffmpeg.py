"""Locate ffmpeg/ffprobe, preferring a copy shipped inside the bundle.

A frozen build carries its own binaries in ``bin/`` when they were supplied at
build time. Otherwise we fall back to PATH, which is how a source checkout and
a distro-packaged install both work.
"""

import os
import shutil

from utils.paths import bundled_bin_dir


def _bundled(name):
    candidate = bundled_bin_dir() / name
    try:
        if candidate.is_file() and os.access(str(candidate), os.X_OK):
            return str(candidate)
    except OSError:
        pass
    return None


def resolve(name="ffmpeg"):
    """Return an absolute path to ``name``, or None if it cannot be found."""
    return _bundled(name) or shutil.which(name)


def ffmpeg_path():
    return resolve("ffmpeg")


def ffprobe_path():
    return resolve("ffprobe")


def available():
    return ffmpeg_path() is not None
