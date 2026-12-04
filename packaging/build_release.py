r"""One-command standalone .exe & Windows Setup builder for WALCOM.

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
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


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

    from walcom import __version__

    zip_base = ROOT / "dist" / f"WALCOM-Windows-x64-v{__version__}"
    print(f"4/5 Creating customer-ready portable archive {zip_base.name}.zip...")
    zip_file = Path(shutil.make_archive(str(zip_base), "zip", root_dir=str(ROOT / "dist"), base_dir="WALCOM"))
    zip_digest = sha256_of(zip_file)
    (zip_file.with_suffix(".zip.sha256")).write_text(f"{zip_digest}  {zip_file.name}\n", encoding="utf-8")
    print(f"   Portable customer package ready: {zip_file} (SHA-256: {zip_digest[:16]}...)")

    search_roots = [
        Path(r"C:\Program Files (x86)"),
        Path(r"C:\Program Files"),
        Path(os.path.expandvars(r"%LOCALAPPDATA%\Programs")),
    ]
    candidates: list[str] = [shutil.which("ISCC") or ""]
    for sr in search_roots:
        if sr.is_dir():
            for d in sorted(sr.glob("Inno Setup*"), reverse=True):
                candidates.append(str(d / "ISCC.exe"))
    iscc = next((c for c in candidates if c and Path(c).exists()), "")
    if iscc:
        print("5/5 Compiling one-click installer with Inno Setup...")
        subprocess.run([iscc, str(HERE / "installer.iss")], cwd=str(HERE), check=True)
        for setup_exe in (ROOT / "dist").glob("WALCOM-Setup-*.exe"):
            digest = sha256_of(setup_exe)
            (setup_exe.with_suffix(".exe.sha256")).write_text(f"{digest}  {setup_exe.name}\n", encoding="utf-8")
            print(f"   Built installer: {setup_exe} (SHA-256: {digest[:16]}...)")
    else:
        print("5/5 Inno Setup (ISCC.exe) not installed — standalone WALCOM.exe and .zip are ready to share.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
