"""Where WALCOM keeps its files: %APPDATA%\\WALCOM on Windows (or $WALCOM_DATA_DIR)."""
from __future__ import annotations

import os
from pathlib import Path

from . import APP_NAME


def data_dir() -> Path:
    override = os.environ.get("WALCOM_DATA_DIR")
    if override:
        d = Path(override)
        d.mkdir(parents=True, exist_ok=True)
        return d
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    d = Path(base) / APP_NAME
    try:
        d.mkdir(parents=True, exist_ok=True)
        probe = d / ".walcom_probe"
        probe.write_bytes(b"")
        probe.unlink(missing_ok=True)
        return d
    except OSError:
        fallback = Path(__file__).resolve().parent.parent / ".local_data"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def settings_file() -> Path:
    return data_dir() / "settings.json"


def audit_file() -> Path:
    return data_dir() / "audit.jsonl"


def log_file() -> Path:
    return data_dir() / "walcom.log"
