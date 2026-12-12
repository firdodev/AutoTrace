# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for AutoTrace.
#   pyinstaller AutoTrace.spec --noconfirm            -> dist\AutoTrace.exe        (single file)
#   set AUTOTRACE_ONEDIR=1 & pyinstaller ...          -> dist\AutoTrace\AutoTrace.exe (folder, faster start)
import os

from PyInstaller.utils.hooks import collect_submodules

ONEDIR = bool(os.environ.get("AUTOTRACE_ONEDIR"))

hidden = (
    collect_submodules("pynput")           # backends are imported dynamically per platform
    + collect_submodules("pyautogui")
    + ["pymsgbox", "pytweening", "pyscreeze", "PIL.Image", "PIL.ImageGrab"]
    + ["recorder", "playback", "storage", "settings", "ui", "common", "workspace"]
)

excludes = [
    "tkinter", "unittest", "test", "pydoc_data", "lib2to3", "distutils",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.Qt3DCore",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets", "PySide6.QtNetwork", "PySide6.QtSql",
    "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    "PySide6.QtSvg", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtDesigner",
    "PySide6.QtHelp", "PySide6.QtTest", "PySide6.QtBluetooth", "PySide6.QtNfc",
    "numpy", "pytest",
]

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=[],
    datas=[("assets/icon.png", "assets"), ("assets/icon.ico", "assets")],
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)

if ONEDIR:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="AutoTrace", console=False,
              icon="assets/icon.ico", uac_admin=False, disable_windowed_traceback=False)
    coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="AutoTrace")
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="AutoTrace", console=False,
              icon="assets/icon.ico", uac_admin=False, upx=False, runtime_tmpdir=None,
              disable_windowed_traceback=False)
