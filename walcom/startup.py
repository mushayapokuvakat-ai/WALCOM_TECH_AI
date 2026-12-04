"""Windows Auto-Start on Boot registration (HKCU\\...\\Run).

Works both when running from source (.venv\\Scripts\\pythonw.exe main.py) and
when packaged as a standalone WALCOM.exe via PyInstaller / Inno Setup.
"""
from __future__ import annotations

import sys
from pathlib import Path

RUN_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "WALCOM"


def launch_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}"'
    py = Path(sys.executable).resolve()
    pyw = py.with_name("pythonw.exe")
    interp = pyw if pyw.exists() else py
    main_py = Path(__file__).resolve().parent.parent / "main.py"
    return f'"{interp}" "{main_py}"'


def is_autostart_enabled() -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_SUBKEY, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, RUN_VALUE_NAME)
            return bool(val)
    except FileNotFoundError:
        return False
    except OSError:
        return False


def set_autostart(enabled: bool) -> bool:
    """Register or unregister WALCOM in HKCU Run, then verify readback."""
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_SUBKEY) as k:
            if enabled:
                winreg.SetValueEx(k, RUN_VALUE_NAME, 0, winreg.REG_SZ, launch_command())
            else:
                try:
                    winreg.DeleteValue(k, RUN_VALUE_NAME)
                except FileNotFoundError:
                    pass
    except OSError:
        return False
    return is_autostart_enabled() == bool(enabled)
