import os
import sys
import json
import time
import shutil
import subprocess
import threading
from dataclasses import dataclass

import requests

from core.ffmpeg import ffmpeg_path
from utils.paths import CONFIG_DIR, resource_path

VERSIONS_FILE = str(CONFIG_DIR / "versions.json")
VENDOR_DIR = str(resource_path("core", "_vendor"))
BUNDLED_YDL = os.path.join(VENDOR_DIR, "yt_dlp")
# Where a self-updated yt-dlp is unpacked. In a packaged build this is the only
# place an update can live, since the bundled copy is read-only.
VENDOR_YTDLP = str(CONFIG_DIR / "vendor_ytdlp")
FALLBACK_VERSION = "2025.03.01"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def load_updated_ytdlp():
    """Swap the in-process yt_dlp for the copy unpacked in VENDOR_YTDLP.

    Simply prepending the directory to sys.path is not enough: PyInstaller
    installs a FrozenImporter into sys.meta_path, which is consulted before the
    path-based finder, so the bundled copy would keep winning. The module is
    therefore loaded explicitly by file location and installed into
    sys.modules, and any module still holding the old object is repointed.
    """
    import importlib.util

    package = os.path.join(VENDOR_YTDLP, "yt_dlp")
    init = os.path.join(package, "__init__.py")
    if not os.path.isfile(init):
        return False, f"no updated yt-dlp at {VENDOR_YTDLP}"

    previous = sys.modules.get("yt_dlp")

    # Drop the old module and any cached submodules so nothing resolves to the
    # bundled copy.
    for key in [k for k in list(sys.modules) if k == "yt_dlp" or k.startswith("yt_dlp.")]:
        del sys.modules[key]

    try:
        spec = importlib.util.spec_from_file_location(
            "yt_dlp", init, submodule_search_locations=[package]
        )
        if spec is None or spec.loader is None:
            return False, "could not build an import spec"
        module = importlib.util.module_from_spec(spec)
        sys.modules["yt_dlp"] = module
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"

    # Repoint consumers that did `import yt_dlp` before the swap.
    if previous is not None:
        for mod in list(sys.modules.values()):
            if mod is None or mod is module:
                continue
            try:
                if getattr(mod, "yt_dlp", None) is previous:
                    mod.yt_dlp = module
            except Exception:  # noqa: BLE001
                continue

    return True, getattr(module, "__version__", "")


@dataclass
class UpdateInfo:
    name: str
    installed: str = ""
    latest: str = ""
    status: str = "unknown"
    message: str = ""


class UpdateEngine:
    PYPI_JSON = "https://pypi.org/pypi/yt-dlp/json"
    GITHUB_API = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
    PIP_CMD = "pip"

    def __init__(self, status_callback=None):
        self._cb = status_callback
        self._lock = threading.Lock()
        self._versions = {}
        self._ytdlp_status = UpdateInfo("yt-dlp")
        self._ffmpeg_status = UpdateInfo("ffmpeg")
        self._running = False
        self._load_versions()

    def _load_versions(self):
        if os.path.exists(VERSIONS_FILE):
            try:
                with open(VERSIONS_FILE) as f:
                    self._versions = json.load(f)
            except Exception:
                self._versions = {}

    def _save_versions(self):
        os.makedirs(os.path.dirname(VERSIONS_FILE), exist_ok=True)
        try:
            with open(VERSIONS_FILE, "w") as f:
                json.dump(self._versions, f, indent=2)
        except Exception:
            pass

    def _notify(self):
        if self._cb:
            try:
                self._cb(self._ytdlp_status, self._ffmpeg_status)
            except Exception:
                pass

    def _parse_version(self, v: str):
        try:
            return tuple(int(x) if x.isdigit() else x for x in v.split("."))
        except Exception:
            return (0,)

    def _get_installed_ytdlp(self) -> str:
        try:
            import yt_dlp

            return getattr(yt_dlp, "__version__", "unknown")
        except Exception:
            return ""

    def _get_pip_path(self) -> str:
        base = sys.exec_prefix
        for name in ("pip", "pip3", "pip3.12"):
            candidate = os.path.join(base, "bin", name)
            if os.path.exists(candidate):
                return candidate
            candidate = os.path.join(base, "Scripts", name)
            if os.path.exists(candidate):
                return candidate
        return "pip"

    def _fetch_latest_ytdlp_version(self) -> str:
        try:
            resp = requests.get(self.PYPI_JSON, timeout=15)
            if resp.status_code == 200:
                data = resp.json()
                urls = data.get("urls", [])
                for u in urls:
                    if u.get("packagetype") == "bdist_wheel":
                        fn = u.get("filename", "")
                        ver = fn.replace("yt_dlp-", "").replace("-py3-none-any.whl", "")
                        return ver
                releases = data.get("releases", {})
                stable = [v for v in releases if "dev" not in v and "pre" not in v]
                stable.sort(key=self._parse_version)
                if stable:
                    return stable[-1]
        except Exception:
            pass
        return ""

    def check_ytdlp(self) -> UpdateInfo:
        with self._lock:
            self._ytdlp_status.status = "checking"
            self._ytdlp_status.message = "Checking yt-dlp version..."
            self._notify()

        installed = self._get_installed_ytdlp()
        latest = self._fetch_latest_ytdlp_version()

        info = UpdateInfo(
            name="yt-dlp",
            installed=installed or "not installed",
            latest=latest or "unknown",
            status="",
            message="",
        )

        if not installed:
            info.status = "missing"
            info.message = "yt-dlp is not installed"
        elif latest and self._parse_version(installed) < self._parse_version(latest):
            info.status = "outdated"
            info.message = f"Update available: {installed} → {latest}"
        else:
            info.status = "current"
            info.message = f"Up-to-date ({installed})" if installed else ""

        if latest:
            info.latest = latest

        with self._lock:
            self._ytdlp_status = info
            self._versions.setdefault("yt_dlp", {})
            self._versions["yt_dlp"]["last_check"] = time.time()
            self._versions["yt_dlp"]["installed"] = installed
            self._versions["yt_dlp"]["latest"] = latest
            self._save_versions()
            self._notify()

        return info

    def _strategy_chain(self):
        chain = [
            ("pip", self._update_via_pip),
            ("PyPI wheel", self._update_via_pypi_wheel),
            ("GitHub release", self._update_via_github),
        ]
        if not is_frozen():
            # Reloading the bundled copy only makes sense from a checkout.
            chain.append(("bundled fallback", self._update_via_bundle))
        return chain

    def _strategy_names(self):
        return [name for name, _ in self._strategy_chain()]

    def update_ytdlp(self) -> UpdateInfo:
        with self._lock:
            self._ytdlp_status.status = "updating"
            self._ytdlp_status.message = "Updating yt-dlp..."
            self._notify()

        chain = self._strategy_chain()

        last_error = ""
        for name, method in chain:
            with self._lock:
                self._ytdlp_status.message = f"Trying {name}..."
                self._notify()
            ok, error = method()
            if ok:
                installed = self._get_installed_ytdlp()
                with self._lock:
                    self._ytdlp_status = UpdateInfo(
                        name="yt-dlp",
                        installed=installed or "ok",
                        latest=self._ytdlp_status.latest,
                        status="current",
                        message=f"Updated via {name} ({installed})" if installed else f"Updated via {name}",
                    )
                    self._versions.setdefault("yt_dlp", {})
                    self._versions["yt_dlp"]["installed"] = installed
                    self._save_versions()
                    self._notify()
                return self._ytdlp_status
            last_error = error or f"{name} failed"

        with self._lock:
            self._ytdlp_status = UpdateInfo(
                name="yt-dlp",
                installed=self._ytdlp_status.installed,
                latest=self._ytdlp_status.latest,
                status="error",
                message=f"All update sources failed. Last: {last_error[:80]}",
            )
            self._notify()
        return self._ytdlp_status

    def _update_via_pip(self):
        if is_frozen():
            # There is no pip, and site-packages is inside a read-only bundle,
            # so this could only ever waste the 120s timeout.
            return False, "pip is unavailable in a packaged build"
        try:
            pip = self._get_pip_path()
            result = subprocess.run(
                [pip, "install", "--upgrade", "yt-dlp"],
                capture_output=True, text=True, timeout=120,
            )
            if result.returncode == 0:
                return True, ""
            return False, result.stderr[:200]
        except Exception as e:
            return False, str(e)

    def _update_via_pypi_wheel(self):
        if is_frozen():
            return False, "pip is unavailable in a packaged build"
        try:
            resp = requests.get(self.PYPI_JSON, timeout=20)
            if resp.status_code != 200:
                return False, f"PyPI status {resp.status_code}"
            data = resp.json()
            urls = data.get("urls", [])
            if not urls:
                return False, "No wheels found on PyPI"
            wheel_url = None
            for u in urls:
                if u.get("url", "").endswith(".whl") and u.get("packagetype") == "bdist_wheel":
                    wheel_url = u["url"]
                    break
            if not wheel_url:
                return False, "No compatible wheel on PyPI"
            wheel_data = requests.get(wheel_url, timeout=60)
            if wheel_data.status_code != 200:
                return False, f"Wheel download failed: {wheel_data.status_code}"
            wheel_path = os.path.join(os.path.dirname(VERSIONS_FILE), "yt-dlp.whl")
            os.makedirs(os.path.dirname(wheel_path), exist_ok=True)
            with open(wheel_path, "wb") as f:
                f.write(wheel_data.content)
            pip = self._get_pip_path()
            result = subprocess.run(
                [pip, "install", "--force-reinstall", wheel_path],
                capture_output=True, text=True, timeout=120,
            )
            try:
                os.remove(wheel_path)
            except Exception:
                pass
            if result.returncode == 0:
                return True, ""
            return False, result.stderr[:200]
        except Exception as e:
            return False, str(e)

    def _update_via_github(self):
        try:
            headers = {"Accept": "application/vnd.github.v3+json"}
            resp = requests.get(self.GITHUB_API, headers=headers, timeout=20)
            if resp.status_code != 200:
                return False, f"GitHub API status {resp.status_code}"
            data = resp.json()
            tag = data.get("tag_name", "")
            assets = data.get("assets", [])
            zip_url = ""
            for a in assets:
                name = a.get("name", "")
                if name.endswith(".zip") and "yt-dlp" in name.lower():
                    zip_url = a.get("browser_download_url", "")
                    break
            if not zip_url:
                return False, f"No zip asset for {tag}"
            zip_data = requests.get(zip_url, timeout=120)
            if zip_data.status_code != 200:
                return False, f"Download failed: {zip_data.status_code}"
            zip_path = os.path.join(os.path.dirname(VERSIONS_FILE), "yt-dlp.zip")
            os.makedirs(os.path.dirname(zip_path), exist_ok=True)
            with open(zip_path, "wb") as f:
                f.write(zip_data.content)
            vendor = os.path.join(os.path.dirname(VERSIONS_FILE), "vendor_ytdlp")
            shutil.rmtree(vendor, ignore_errors=True)
            os.makedirs(vendor, exist_ok=True)
            import zipfile
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(vendor)
            try:
                os.remove(zip_path)
            except Exception:
                pass
            extracted = os.path.join(vendor, "yt-dlp")
            if os.path.exists(extracted):
                dest = os.path.join(vendor, "yt_dlp")
                if os.path.exists(dest):
                    shutil.rmtree(dest, ignore_errors=True)
                os.rename(extracted, dest)
            # Take effect now rather than at the next launch, and report
            # honestly if the unpacked copy will not import.
            return load_updated_ytdlp()
        except Exception as e:
            return False, str(e)

    def _update_via_bundle(self):
        if not os.path.exists(BUNDLED_YDL):
            return False, "No bundled fallback found"
        if is_frozen():
            # Reloading the copy already inside the bundle changes nothing, so
            # reporting success here would claim an update that never happened.
            return False, "bundled copy is read-only in a packaged build"
        try:
            sys.path.insert(0, VENDOR_DIR)
            import importlib
            importlib.reload(__import__("yt_dlp"))
            return True, ""
        except ImportError:
            return False, "Bundled yt-dlp not importable"
        except Exception as e:
            return False, f"Bundle error: {e}"

    def check_ffmpeg(self) -> UpdateInfo:
        info = UpdateInfo(name="ffmpeg")

        found = ffmpeg_path()
        if found:
            try:
                result = subprocess.run(
                    [found, "-version"],
                    capture_output=True, text=True, timeout=10,
                )
                first = result.stdout.split("\n")[0] if result.stdout else "ffmpeg"
                info.installed = first[:60]
                info.status = "available"
                info.message = f"Found: {first[:60]}"
            except Exception:
                info.status = "error"
                info.message = "ffmpeg binary found but not working"
        else:
            info.status = "missing"
            info.message = "ffmpeg not found in PATH. Install ffmpeg for video/audio merging."

        with self._lock:
            self._ffmpeg_status = info
            self._notify()
        return info

    def get_status(self):
        with self._lock:
            return self._ytdlp_status, self._ffmpeg_status
