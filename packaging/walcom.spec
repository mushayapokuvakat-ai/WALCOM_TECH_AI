# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for WALCOM standalone Windows desktop build."""
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
ICON_PATH = Path(SPECPATH).resolve() / "walcom.ico"
VERSION_FILE = Path(SPECPATH).resolve() / "version_info.txt"

datas = [
    (str(ROOT / "plugins"), "plugins"),
    *collect_data_files("faster_whisper"),
    *collect_data_files("piper_tts"),
    *collect_data_files("docx"),
    *collect_data_files("pptx"),
]

hiddenimports = [
    *collect_submodules("walcom"),
    *collect_submodules("google.genai"),
    "pypdf",
    "docx",
    "pptx",
    "openpyxl",
    "cv2",
    "win32crypt",
    "win32clipboard",
    "win32gui",
    "win32process",
    "win32com",
    "win32com.client",
    "pythoncom",
    "comtypes.stream",
]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "pytest", "scipy", "sklearn", "openwakeword"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="WALCOM",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ICON_PATH) if ICON_PATH.exists() else None,
    version=str(VERSION_FILE) if VERSION_FILE.exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="WALCOM",
)
