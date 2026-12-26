# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for UVI - Download Manager.

Produces a one-dir bundle: the .deb ships it under /usr/lib/uvi and exposes
/usr/bin/uvi. one-dir keeps startup fast and the package layout predictable.
"""

import sys
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent
VERSION = "1.0.0"

# Debian wants a lowercase binary; the Windows build is capitalised.
EXE_NAME = "UVI" if sys.platform == "win32" else "uvi"

# The app only imports QtCore, QtGui and QtWidgets. Everything below is unused
# weight; PySide6-Essentials ships it all and it dominates bundle size.
EXCLUDES = [
    "PySide6.Qt3DAnimation", "PySide6.Qt3DCore", "PySide6.Qt3DExtras",
    "PySide6.Qt3DInput", "PySide6.Qt3DLogic", "PySide6.Qt3DRender",
    "PySide6.QtBluetooth", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtGraphs", "PySide6.QtGraphsWidgets", "PySide6.QtHelp",
    "PySide6.QtHttpServer", "PySide6.QtLocation", "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets", "PySide6.QtNfc", "PySide6.QtPdf",
    "PySide6.QtPdfWidgets", "PySide6.QtPositioning", "PySide6.QtPrintSupport",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuick3D",
    "PySide6.QtQuickControls2", "PySide6.QtQuickTest", "PySide6.QtQuickWidgets",
    "PySide6.QtRemoteObjects", "PySide6.QtScxml", "PySide6.QtSensors",
    "PySide6.QtSerialBus", "PySide6.QtSerialPort", "PySide6.QtSpatialAudio",
    "PySide6.QtSql", "PySide6.QtStateMachine", "PySide6.QtSvgWidgets",
    "PySide6.QtTest", "PySide6.QtTextToSpeech", "PySide6.QtUiTools",
    "PySide6.QtWebChannel", "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineQuick", "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebSockets", "PySide6.QtWebView", "PySide6.QtXml",
    "tkinter", "unittest", "pydoc_data", "test",
]

datas = [
    (str(ROOT / "extensions" / "chrome"), "extensions/chrome"),
]

# Optional: static ffmpeg/ffmpeg dropped in by hand make the bundle fully
# standalone. Absent, the .deb declares ffmpeg as a Depends instead.
bundled_ffmpeg = ROOT / "packaging" / "ffmpeg"
binaries = []
if bundled_ffmpeg.is_dir():
    binaries = [
        (str(p), "bin") for p in sorted(bundled_ffmpeg.iterdir()) if p.is_file()
    ]
    print(f"[uvi.spec] bundling {len(binaries)} binary/binaries from {bundled_ffmpeg}")

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hookspath=[],
    hooksconfig={},
    hiddenimports=[],
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=EXE_NAME,
    debug=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=EXE_NAME,
)
