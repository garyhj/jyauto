# -*- mode: python ; coding: utf-8 -*-
"""Lean PyInstaller spec for jyauto.exe (strips unused Qt6 modules, software OpenGL, and translations)."""

EXCLUDES = [
    "tkinter",
    "unittest",
    "pydoc",
    "test",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtDesigner",
    "PySide6.QtGraphs",
    "PySide6.QtHelp",
    "PySide6.QtHttpServer",
    "PySide6.QtLocation",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtNetwork",
    "PySide6.QtNetworkAuth",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtPositioning",
    "PySide6.QtPrintSupport",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuick3D",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuickWidgets",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtSql",
    "PySide6.QtStateMachine",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtTest",
    "PySide6.QtTextToSpeech",
    "PySide6.QtUiTools",
    "PySide6.QtWebChannel",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebSockets",
    "PySide6.QtXml",
]

DROP_BINARY_KEYWORDS = (
    "opengl32sw",
    "d3dcompiler",
    "qt6pdf",
    "qt6qml",
    "qt6quick",
    "qt6network",
    "qt6svg",
    "qt6sql",
    "qt6multimedia",
    "qt6webengine",
    "opencv_videoio_ffmpeg",
)

a = Analysis(
    ["src/jyauto/main.py"],
    pathex=["src"],
    binaries=[],
    datas=[
        ("configs", "configs"),
        ("assets", "assets"),
    ],
    hiddenimports=[
        "ctypes.wintypes",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=1,
)

# Filter out bulky unused Qt/OpenCV DLLs and translation packs
a.binaries = [
    b for b in a.binaries
    if not any(kw in b[0].lower() for kw in DROP_BINARY_KEYWORDS)
]
a.datas = [
    d for d in a.datas
    if "translations" not in d[0].lower()
]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="jyauto",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    uac_admin=True,
)
