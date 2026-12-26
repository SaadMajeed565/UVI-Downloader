"""Locate ffmpeg/ffprobe, preferring a copy shipped inside the bundle.

A frozen build carries its own binaries in ``bin/`` when they were supplied at
build time. Otherwise we fall back to PATH, which is how a source checkout and
a distro-packaged install both work.
"""

import os
import shutil

from utils.paths import bundled_bin_dir


def _bundled(name):
    names = [name]
    if os.name == "nt" and not name.lower().endswith(".exe"):
        names.insert(0, name + ".exe")
    for n in names:
        candidate = bundled_bin_dir() / n
        try:
            if candidate.is_file() and (os.name == "nt" or os.access(str(candidate), os.X_OK)):
                return str(candidate)
        except OSError:
            pass
    return None


def resolve(name="ffmpeg"):
    """Return an absolute path to ``name``, or None if it cannot be found."""
    bundled = _bundled(name)
    if bundled:
        return bundled
    found = shutil.which(name)
    if found:
        return found
    if os.name == "nt" and not name.lower().endswith(".exe"):
        return shutil.which(name + ".exe")
    return None


def ffmpeg_path():
    return resolve("ffmpeg")


def ffprobe_path():
    return resolve("ffprobe")


def available():
    return ffmpeg_path() is not None
