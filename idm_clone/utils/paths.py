"""Filesystem locations that differ between a source checkout and a frozen bundle.

Every writable path lives under ``~/.uvi`` so the app works from a read-only
AppImage, a ``/usr/lib`` install, or a Windows ``Program Files`` directory.
"""

import os
import shutil
import sys
from pathlib import Path

APP_DIR_NAME = "uvi"
LEGACY_DIR_NAME = "idm_clone"

CONFIG_DIR = Path.home() / f".{APP_DIR_NAME}"
LEGACY_CONFIG_DIR = Path.home() / f".{LEGACY_DIR_NAME}"


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def resource_path(*parts):
    """Resolve a path against the bundle root, frozen or not."""
    if is_frozen():
        base = getattr(sys, "_MEIPASS", None)
        if not base:
            base = Path(sys.executable).resolve().parent
    else:
        base = Path(__file__).resolve().parent.parent
    return Path(base).joinpath(*parts)


def bundled_bin_dir():
    return resource_path("bin")


def settings_file():
    return CONFIG_DIR / "settings.json"


def ensure_config_dir():
    """Create ``~/.uvi``, adopting a legacy ``~/.idm_clone`` if one exists.

    Importing any module that resolves a config path can create ``~/.uvi``
    before this ever runs, so a plain "does the destination exist" check would
    silently skip the migration and strand the user's settings. The two cases
    are therefore handled separately:

    * destination missing -- move the whole directory, which is atomic and
      keeps history, queue state, the browser token and the version cache
      together;
    * destination present but uninitialised -- copy across only the files that
      are not already there, never clobbering newer state.
    """
    if not CONFIG_DIR.is_dir():
        if LEGACY_CONFIG_DIR.is_dir():
            try:
                os.replace(LEGACY_CONFIG_DIR, CONFIG_DIR)
                return CONFIG_DIR
            except OSError:
                pass
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        return CONFIG_DIR

    if LEGACY_CONFIG_DIR.is_dir() and not _looks_initialised(CONFIG_DIR):
        _merge_legacy(LEGACY_CONFIG_DIR, CONFIG_DIR)

    return CONFIG_DIR


def _looks_initialised(directory):
    return (directory / "settings.json").exists()


def _merge_legacy(legacy, destination):
    """Copy legacy files that the destination does not already have."""
    try:
        for entry in legacy.iterdir():
            target = destination / entry.name
            if target.exists():
                continue
            if entry.is_dir():
                shutil.copytree(entry, target, dirs_exist_ok=True)
            else:
                shutil.copy2(entry, target)
    except OSError:
        # A partial merge still leaves the newer state authoritative.
        pass
