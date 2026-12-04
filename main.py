"""WALCOM — entry point."""
from __future__ import annotations

import ctypes
import logging
import sys
from logging.handlers import RotatingFileHandler

from PySide6.QtWidgets import QApplication

from walcom import APP_NAME, paths
from walcom.settings import Settings
from walcom.telemetry import install_crash_hooks
from walcom.ui.hud import WalcomHUD
from walcom.ui.onboarding import OnboardingWizard


def _setup_logging() -> None:
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    root = logging.getLogger("walcom")
    root.setLevel(logging.INFO)
    try:
        fh = RotatingFileHandler(
            paths.log_file(), maxBytes=2_000_000, backupCount=2, encoding="utf-8"
        )
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except Exception:
        pass
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    root.addHandler(sh)


def main() -> int:
    _setup_logging()
    install_crash_hooks()
    if sys.platform == "win32":
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_ssize_t(-4))
        except Exception:
            pass
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("WALCOM.Assistant.1")
        except Exception:
            pass

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)

    settings = Settings.load()
    if settings.api_key_token and not paths.settings_file().exists():
        try:
            settings.save()
        except Exception:
            pass

    if not settings.onboarding_completed:
        wiz = OnboardingWizard(settings)
        wiz.exec()

    hud = WalcomHUD(settings)
    hud.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
