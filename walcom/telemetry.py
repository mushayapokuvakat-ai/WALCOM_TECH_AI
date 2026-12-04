"""Opt-in crash diagnostics for WALCOM (privacy-first, off by default).

When `settings.crash_reports_opt_in` is enabled, unhandled main-thread and
worker-thread exceptions are scrubbed of API keys, tokens, and Windows home
usernames before being saved locally to `%APPDATA%\\WALCOM\\crashes\\`.
"""
from __future__ import annotations

import json
import platform
import re
import sys
import threading
import time
import traceback
from pathlib import Path

from . import __version__, paths
from .settings import Settings

MAX_CRASH_FILES = 20

_SCRUB_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"AIza[0-9A-Za-z_\-]{20,}"), "[REDACTED_GEMINI_KEY]"),
    (re.compile(r"Bearer\s+[0-9A-Za-z._\-]+", re.IGNORECASE), "Bearer [REDACTED_TOKEN]"),
    (re.compile(r"dpapi:[A-Za-z0-9+/=]+"), "dpapi:[REDACTED]"),
    (re.compile(r"([A-Za-z]:\\Users\\)[^\\/\s\"']+", re.IGNORECASE), r"\1<user>"),
]


def crashes_dir() -> Path:
    d = paths.data_dir() / "crashes"
    d.mkdir(parents=True, exist_ok=True)
    return d


def scrub_sensitive_text(text: str) -> str:
    out = text
    for pat, repl in _SCRUB_PATTERNS:
        out = pat.sub(repl, out)
    return out


def record_crash(exc_type, exc_val, exc_tb, thread_name: str = "main") -> Path | None:
    if not Settings.load().crash_reports_opt_in:
        return None
    raw_tb = "".join(traceback.format_exception(exc_type, exc_val, exc_tb))
    clean_tb = scrub_sensitive_text(raw_tb)
    payload = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "version": __version__,
        "python": platform.python_version(),
        "os": f"{platform.system()} {platform.release()}",
        "thread": thread_name,
        "exception": exc_type.__name__ if exc_type else "Exception",
        "message": scrub_sensitive_text(str(exc_val)),
        "traceback": clean_tb,
    }
    folder = crashes_dir()
    out_file = folder / f"crash_{time.strftime('%Y%m%d_%H%M%S')}_{int(time.time() * 1000) % 1000:03d}.json"
    out_file.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    # Prune oldest crash files beyond MAX_CRASH_FILES
    existing = sorted(folder.glob("crash_*.json"), key=lambda p: p.stat().st_mtime)
    for old in existing[:-MAX_CRASH_FILES]:
        old.unlink(missing_ok=True)
    return out_file


def install_crash_hooks() -> None:
    orig_sys_hook = sys.excepthook

    def _sys_hook(exc_type, exc_val, exc_tb):
        try:
            record_crash(exc_type, exc_val, exc_tb, thread_name="main")
        except Exception:
            pass
        orig_sys_hook(exc_type, exc_val, exc_tb)

    def _thread_hook(args: threading.ExceptHookArgs):
        try:
            tname = args.thread.name if args.thread else "worker"
            record_crash(args.exc_type, args.exc_value, args.exc_traceback, thread_name=tname)
        except Exception:
            pass

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook
