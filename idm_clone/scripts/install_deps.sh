#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
VENDOR_DIR="$PROJECT_DIR/core/_vendor"
YDL_DIR="$VENDOR_DIR/yt_dlp"

echo "==> UVI: Bundling yt-dlp fallback"

VENV_PYTHON="${PROJECT_DIR}/../venv/bin/python3"
if [ ! -f "$VENV_PYTHON" ]; then
    VENV_PYTHON="python3"
fi

"$VENV_PYTHON" -c "
import requests, io, zipfile, os, shutil

VENDOR = '$VENDOR_DIR'
YDL = '$YDL_DIR'

resp = requests.get('https://pypi.org/pypi/yt-dlp/json', timeout=20)
data = resp.json()

wheel_url = None
for u in data['urls']:
    if u.get('packagetype') == 'bdist_wheel':
        wheel_url = u['url']
        break

if not wheel_url:
    print('ERROR: No wheel found on PyPI')
    exit(1)

print(f'Downloading: {wheel_url.split(\"/\")[-1]}')
wheel_data = requests.get(wheel_url, timeout=120)
buf = io.BytesIO(wheel_data.content)

shutil.rmtree(YDL, ignore_errors=True)
os.makedirs(VENDOR, exist_ok=True)

with zipfile.ZipFile(buf) as zf:
    zf.extractall(VENDOR)

if os.path.isfile(os.path.join(YDL, '__init__.py')):
    size = sum(os.path.getsize(os.path.join(dirpath, f)) for dirpath, _, files in os.walk(YDL) for f in files)
    print(f'Bundled OK ({size/1024:.0f} KB)')
else:
    print('ERROR: extraction failed')
    exit(1)
"

echo "==> Done"
