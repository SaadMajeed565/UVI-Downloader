# Packaging

## Linux (.deb)

```sh
./packaging/build_deb.sh
```

Output: `dist/uvi-download-manager_1.0.0_amd64.deb` (about 68 MB compressed,
216 MB installed).

Install with `sudo apt install ./dist/uvi-download-manager_1.0.0_amd64.deb`.
That pulls in ffmpeg and the Qt/X11 runtime automatically.

`SKIP_FREEZE=1` reuses an existing `dist/uvi/` instead of re-running
PyInstaller, which is useful when only packaging metadata changed.

### Compatibility

Built on Ubuntu 24.04, but `dpkg-shlibdeps` resolved the binaries' actual
symbol requirements to `libc6 (>= 2.34)`, so the declared floor is older than
the build host. That is a *declared* floor, not a tested one: this has only been
run on Ubuntu 24.04. If you need it on older distributions, build on the
oldest base you intend to support, because glibc is forward-compatible only.

## Windows (.exe)

```powershell
.\packaging\build_windows.ps1
```

Must be run on Windows; PyInstaller does not cross-compile. Output is
`dist\UVI\UVI.exe`. Two things the script warns about that you will need to
deal with before shipping:

1. **Visual C++ runtime.** PySide6's Qt DLLs are MSVC builds and PyInstaller
   does not bundle the CRT, so on a clean Windows machine the exe can fail
   with `VCRUNTIME140.dll is missing`. Ship an installer that runs the
   Microsoft redistributable, or bundle the CRT DLLs. Test on a clean VM.
2. **ffmpeg.** Declared as a Linux `Depends:` entry, which has no equivalent on
   Windows. Either ship ffmpeg/ffprobe beside the exe, or require it on PATH.

## ffmpeg

The `.deb` declares `ffmpeg` as a dependency instead of bundling it, because
the distro build links against 215 shared libraries and is impractical to
relocate. For a fully standalone build, drop static x86_64 binaries at:

```
packaging/ffmpeg/ffmpeg
packaging/ffmpeg/ffprobe
```

The spec bundles anything in that directory automatically and
`utils/paths.resource_path()` makes `core/ffmpeg.py` prefer the bundled copy
over anything on PATH. With no directory present, both the bundle and the
resolver fall back cleanly.

If you do redistribute ffmpeg, note that the GPL-2 static builds oblige you to
ship the license and a source offer. Record the exact build in
`packaging/copyright`.

## Verifying an install

Every build carries a diagnostic mode:

```sh
uvi --selftest
```

It prints, and writes `~/.uvi/selftest.json`, the resolved app name, whether it
is running frozen, the config directory, the bundle resource root, whether the
browser extension is present, the ffmpeg/ffprobe paths, and the versions of
PySide6, yt-dlp, libtorrent and requests. This is the fastest way to confirm a
packaged build is sound.

## Outstanding before public distribution

- `packaging/copyright` records accurate SPDX identifiers, but the full license
  texts are not yet included.
- The LGPL-3.0 section 4 obligation for the bundled PySide6/Qt 6 (convey or
  offer, for three years, the Corresponding Source of the exact version) is
  **not** discharged.
- `Maintainer:` in the control file is a placeholder.
- The libtorrent license is recorded as BSD-3 from package metadata; libtorrent
  2.x upstream uses BSL-1.0. Check the wheel and correct it.
