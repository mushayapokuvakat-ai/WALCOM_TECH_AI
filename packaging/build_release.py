"""One-command standalone .exe & Windows Setup builder for WALCOM.

Usage:
    .\.venv\Scripts\python.exe packaging\build_release.py
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def generate_icon(dest: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen

    _app = QGuiApplication.instance() or QGuiApplication([])
    img = QImage(256, 256, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#0b1120"))
    p.setPen(QPen(QColor("#38bdf8"), 10))
    p.drawEllipse(16, 16, 224, 224)
    p.setBrush(QColor("#10b981"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(76, 76, 104, 104)
    p.end()
    img.save(str(dest), "ICO")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    print("1/4 Running test suite...")
    subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=str(ROOT), check=True)

    print("2/4 Generating application icon...")
    ico = HERE / "walcom.ico"
    generate_icon(ico)

    print("3/4 Building standalone WALCOM.exe via PyInstaller...")
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("Installing PyInstaller into virtualenv...")
        subprocess.run([sys.executable, "-m", "pip", "install", "pyinstaller"], check=True)

    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", str(HERE / "walcom.spec")],
        cwd=str(ROOT),
        check=True,
    )

    exe_path = ROOT / "dist" / "WALCOM" / "WALCOM.exe"
    print(f"   Built standalone app: {exe_path}")

    iscc = shutil.which("ISCC") or r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
    if Path(iscc).exists():
        print("4/4 Compiling one-click installer with Inno Setup...")
        subprocess.run([iscc, str(HERE / "installer.iss")], cwd=str(HERE), check=True)
        for setup_exe in (ROOT / "dist").glob("WALCOM-Setup-*.exe"):
            digest = sha256_of(setup_exe)
            (setup_exe.with_suffix(".exe.sha256")).write_text(f"{digest}  {setup_exe.name}\n", encoding="utf-8")
            print(f"   Built installer: {setup_exe} (SHA-256: {digest[:16]}...)")
    else:
        print("4/4 Inno Setup (ISCC.exe) not installed — standalone dist\\WALCOM\\WALCOM.exe is ready.")
        print("    Install Inno Setup 6 (https://jrsoftware.org/isinfo.php) to wrap it into WALCOM-Setup.exe.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
