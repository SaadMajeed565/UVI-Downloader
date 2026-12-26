# UVI Downloader

UVI Downloader is a desktop download manager (PySide6) with support for:

- Direct HTTP/HTTPS downloads (multi-connection segmented downloads)
- Media downloads via `yt-dlp`
- Torrent/magnet downloads via `libtorrent`
- Browser integration (Chrome/Chromium extension + native messaging / local HTTP bridge)

## Requirements

- Python 3.10+ (tested with Python 3.12)
- Linux/Windows/macOS (Linux is the primary dev environment)
- `ffmpeg` and `ffprobe` installed and available on `PATH` (required for media merge/remux)

### Install ffmpeg

Ubuntu/Debian:

```bash
sudo apt update
sudo apt install ffmpeg
```

macOS (Homebrew):

```bash
brew install ffmpeg
```

Windows:
- Install ffmpeg and make sure `ffmpeg`/`ffprobe` are on your `PATH`.

## Setup (recommended: virtual environment)

Clone the repo and create a local `venv` (the `venv/` folder is not committed to git):

```bash
git clone https://github.com/SaadMajeed565/UVI-Downloader.git
cd UVI-Downloader

python3 -m venv venv
source venv/bin/activate
```

Install dependencies:

```bash
pip install --upgrade pip
pip install -r idm_clone/requirements.txt
```

> Note: On some systems, after activation you may need to use `python3` (or the venv binary directly) if `python` is not mapped.

## Run

From the project root:

```bash
source venv/bin/activate
python idm_clone/main.py
```

Or without activating the venv:

```bash
./venv/bin/python idm_clone/main.py
```

If you are inside the `idm_clone/` directory:

```bash
../venv/bin/python main.py
```

## Browser Extension (Chrome/Chromium)

The extension source is in:

```text
idm_clone/extensions/chrome
```

### 1) Load the extension

1. Open `chrome://extensions`
2. Enable **Developer mode**
3. Click **Load unpacked**
4. Select `idm_clone/extensions/chrome`

### 2) Connect extension to UVI

UVI supports two connection methods:

- **Native messaging (recommended)**
- **HTTP fallback** (`http://127.0.0.1:27121`) using a local token

#### Native messaging setup (Linux)

Run the installer script and provide your extension ID (shown on `chrome://extensions`):

```bash
cd UVI-Downloader
UVI_EXTENSION_ID=<your_extension_id> bash idm_clone/scripts/install_extension.sh
```

When prompted, choose `y` to register the native messaging host. Then restart Chrome.

#### HTTP fallback setup

1. Start UVI once (it creates a token file at `~/.uvi/browser_token`)
2. Open the extension **Options** page
3. Paste the token into the **API Token** field

## Useful Commands

Self-test (checks paths/tools/modules):

```bash
./venv/bin/python idm_clone/main.py --selftest
```

## Project Structure

```text
idm_clone/
  core/        # download engines (HTTP/media/torrent), queue, browser bridge
  ui/          # PySide6 UI
  extensions/  # browser extension
  scripts/     # install/helper scripts
  tests/       # test modules
```

## Troubleshooting

- **`ModuleNotFoundError: No module named 'PySide6'`**
  - You are using the wrong Python interpreter. Run with `./venv/bin/python ...` or activate the venv first.

- **Chrome shows “Specified native messaging host not found”**
  - Native host is not registered (or extension ID mismatch). Re-run `install_extension.sh` with the correct `UVI_EXTENSION_ID`, then restart Chrome.
  - Or configure the HTTP fallback token in extension options.

- **Media downloads fail to merge/convert**
  - Make sure `ffmpeg` and `ffprobe` are installed and on `PATH`.

## Development / Tests

Run tests:

```bash
./venv/bin/python idm_clone/tests/run_all.py
```
