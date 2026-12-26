#!/usr/bin/env bash
# Build uvi-download-manager_<version>_amd64.deb
#
# Two stages: PyInstaller produces a one-dir bundle, then we assemble a Debian
# package tree by hand and call dpkg-deb. debhelper is not used deliberately --
# it is absent here and would add a debian/ source package for no benefit.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PKG="uvi-download-manager"
VERSION="${UVI_VERSION:-1.0.0}"
ARCH="amd64"
# Shown to anyone whose install breaks, so it needs to be a real mailbox.
MAINTAINER="${UVI_MAINTAINER:-Saad Majeed <saadmajeed.dev@gmail.com>}"
PY="${PYTHON:-$ROOT/../venv/bin/python3}"
WORK="$ROOT/build/deb"
DIST="$ROOT/dist"
STAGE="$WORK/${PKG}_${VERSION}_${ARCH}"

echo "==> Cleaning"
rm -rf "$WORK"
mkdir -p "$WORK" "$DIST"

echo "==> Rendering icons"
QT_QPA_PLATFORM=offscreen "$PY" packaging/make_icons.py

echo "==> Freezing with PyInstaller (this takes a few minutes)"
if [ "${SKIP_FREEZE:-0}" = "1" ] && [ -x "$DIST/uvi/uvi" ]; then
    echo "    SKIP_FREEZE=1 and dist/uvi/uvi exists, reusing it"
else
    rm -rf "$DIST/uvi" "$ROOT/build/uvi"
    "$PY" -m PyInstaller --noconfirm --distpath "$DIST" --workpath "$ROOT/build/uvi" \
        packaging/uvi.spec
fi

if [ ! -x "$DIST/uvi/uvi" ]; then
    echo "ERROR: PyInstaller did not produce $DIST/uvi/uvi" >&2
    exit 1
fi

echo "==> Assembling package tree"
mkdir -p "$STAGE/DEBIAN"
mkdir -p "$STAGE/usr/lib/uvi"
mkdir -p "$STAGE/usr/bin"
mkdir -p "$STAGE/usr/share/applications"
mkdir -p "$STAGE/usr/share/doc/$PKG"

cp -a "$DIST/uvi/." "$STAGE/usr/lib/uvi/"

# Wrapper rather than a symlink: PyInstaller locates its bundle relative to the
# real executable path, and a symlink from /usr/bin is resolved ambiguously.
cat > "$STAGE/usr/bin/uvi" <<'WRAPPER'
#!/bin/sh
exec /usr/lib/uvi/uvi "$@"
WRAPPER
chmod 0755 "$STAGE/usr/bin/uvi"

install -m 0644 packaging/uvi-download-manager.desktop \
    "$STAGE/usr/share/applications/$PKG.desktop"
install -m 0644 packaging/copyright \
    "$STAGE/usr/share/doc/$PKG/copyright"

for size in 16 48 128 256 512; do
    target="$STAGE/usr/share/icons/hicolor/${size}x${size}/apps"
    mkdir -p "$target"
    install -m 0644 "packaging/icons/${size}x${size}/apps/uvi.png" "$target/uvi.png"
done

# The browser extension ships inside the bundle, but a copy under the user's
# config dir is what the extension installer hands to the browser.
echo "==> Resolving runtime dependencies with dpkg-shlibdeps"
mkdir -p "$WORK/debian"
printf 'Source: %s\n' "$PKG" > "$WORK/debian/control"

# The bootloader on its own reports almost nothing, because Qt and the other
# bundled libraries live in _internal. Scan the Qt core libraries so external
# deps like libglib and libstdc++ appear.
#
# The platform plugins are deliberately NOT passed to dpkg-shlibdeps:
# libqxcb.so needs libxcb-cursor.so.0, which is absent on this build host, so
# shlibdeps exits 2 on it. Its requirements are listed explicitly below
# instead, derived from the plugin's DT_NEEDED entries and resolved with dpkg.
SHLIB_TARGETS=(
    "$STAGE/usr/lib/uvi/uvi"
    "$STAGE/usr/lib/uvi/_internal/PySide6/Qt/lib/libQt6Core.so.6"
    "$STAGE/usr/lib/uvi/_internal/PySide6/Qt/lib/libQt6Gui.so.6"
    "$STAGE/usr/lib/uvi/_internal/PySide6/Qt/lib/libQt6Widgets.so.6"
    "$STAGE/usr/lib/uvi/_internal/PySide6/Qt/lib/libQt6Network.so.6"
    "$STAGE/usr/lib/uvi/_internal/PySide6/Qt/lib/libQt6DBus.so.6"
)

DEPS=""
if RAW="$(cd "$WORK" && dpkg-shlibdeps -O -lno-pkg-config-libs --ignore-missing-info \
        "${SHLIB_TARGETS[@]}" 2>/dev/null)"; then
    DEPS="$(printf '%s' "$RAW" \
        | sed -e 's/^[[:space:]]*shlibs:Depends=//' \
              -e 's/[[:space:]]*,[[:space:]]*/, /g' \
              -e 's/^, //' -e 's/[[:space:]]*$//')"
    echo "    resolved from ${#SHLIB_TARGETS[@]} ELF objects"
else
    echo "    WARNING: dpkg-shlibdeps failed; using a conservative fallback" >&2
    DEPS="libc6, libstdc++6, libgcc-s1, libglib2.0-0, zlib1g"
fi

# Qt platform plugin requirements, from readelf -d on the bundled plugins.
# Both display paths need to work: xcb for X11, wayland for Wayland.
PLUGIN_DEPS="
libgl1
libx11-6
libx11-xcb1
libxcb1
libxcb-cursor0
libxcb-icccm4
libxcb-image0
libxcb-keysyms1
libxcb-randr0
libxcb-render0
libxcb-render-util0
libxcb-shape0
libxcb-shm0
libxcb-sync1
libxcb-util1
libxcb-xfixes0
libxcb-xkb1
libxkbcommon0
libxkbcommon-x11-0
libwayland-client0
libwayland-cursor0
libegl1
libfontconfig1
libdbus-1-3
"

# ffmpeg is declared rather than bundled: the distro build is dynamically
# linked against 215 shared libraries, so shipping the binary is impractical.
# Dedupe on the package name, preferring a versioned constraint over a bare one.
DEPS="$(printf '%s\n%s\n%s\n' "$DEPS" "$PLUGIN_DEPS" "ffmpeg" \
    | tr ',' '\n' | sed 's/^[[:space:]]*//; s/[[:space:]]*$//' \
    | awk 'NF {
        n = $1
        sub(/\(.*/, "", n)
        sub(/:.*/, "", n)
        if (!(n in best) || (/\(/ && best[n] !~ /\(/)) best[n] = $0
      }
      END { for (n in best) print best[n] }' \
    | sort | paste -sd, - | sed 's/,/, /g')"
echo "    Depends: $DEPS"

echo "==> Writing control"
cat > "$STAGE/DEBIAN/control" <<CONTROL
Package: $PKG
Version: $VERSION
Section: net
Priority: optional
Architecture: $ARCH
Maintainer: $MAINTAINER
Installed-Size: $(du -ks "$STAGE/usr/lib/uvi" | cut -f1)
Depends: $DEPS
Description: Accelerated downloads, media grabbing and torrents
 UVI is a download manager with multi-segment acceleration, a media grabber
 for YouTube and other sites, and BitTorrent support. It keeps a system tray
 presence, can intercept browser downloads through an optional extension, and
 stores all of its state under the per-user config directory.
CONTROL

# No postinst: the browser integration is opt-in. Registering a native
# messaging host needs the extension ID, which is only known once the user has
# loaded the unpacked extension, so scripts/install_extension.sh does it.
cat > "$STAGE/DEBIAN/postinst" <<'POSTINST'
#!/bin/sh
set -e
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -f /usr/share/icons/hicolor || true
fi
exit 0
POSTINST
chmod 0755 "$STAGE/DEBIAN/postinst"

cat > "$STAGE/DEBIAN/postrm" <<'POSTRM'
#!/bin/sh
set -e
if [ "$1" = "remove" ] || [ "$1" = "purge" ]; then
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database -q /usr/share/applications || true
    fi
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -q -f /usr/share/icons/hicolor || true
    fi
fi
exit 0
POSTRM
chmod 0755 "$STAGE/DEBIAN/postrm"

# dpkg requires the package's own uid/gid when not using --root-owner-group.
chown -R 0:0 "$STAGE" 2>/dev/null || true

echo "==> Building .deb"
OUT="$DIST/${PKG}_${VERSION}_${ARCH}.deb"
dpkg-deb --root-owner-group --build "$STAGE" "$OUT"

echo
echo "==> Built $OUT"
ls -lh "$OUT" | awk '{print "    size: "$5}'
dpkg-deb --info "$OUT" | sed 's/^/    /'
