"""Anywhere-Over-Internet Remote Tunnel & Optional Private Telegram Bridge for WALCOM.

Lets the user control their laptop from anywhere (mobile data in another part of
town or another city) as long as the laptop is connected to Wi-Fi:
  1. Outbound encrypted HTTPS Quick Tunnel via `cloudflared` (auto-downloaded on
     demand into `%APPDATA%\\WALCOM\\bin\\`, protected by WALCOM's 160-bit pairing
     token & HttpOnly session cookie).
  2. Optional Private Telegram Bot long-polling bridge locked strictly to the
     owner's `telegram_allowed_chat_id`.
"""
from __future__ import annotations

import logging
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Callable

import httpx

from . import paths
from .settings import Settings

log = logging.getLogger("walcom.tunnel")

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
CLOUDFLARED_WIN_URL = (
    "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
)
_TRYCF_RE = re.compile(r"https://[a-z0-9\-]+\.trycloudflare\.com", re.IGNORECASE)


def cloudflared_binary() -> Path:
    found = shutil.which("cloudflared")
    if found:
        return Path(found)
    d = paths.data_dir() / "bin"
    d.mkdir(parents=True, exist_ok=True)
    return d / "cloudflared.exe"


def ensure_cloudflared(on_status: Callable[[str], None] | None = None) -> Path:
    exe = cloudflared_binary()
    if exe.exists() and exe.stat().st_size > 5_000_000:
        return exe
    if on_status:
        on_status("Downloading encrypted tunnel helper (~35 MB, one-time)...")
    tmp = exe.with_suffix(".part")
    urllib.request.urlretrieve(CLOUDFLARED_WIN_URL, str(tmp))  # noqa: S310
    tmp.replace(exe)
    return exe


class AnywhereTunnel:
    """Manages an outbound HTTPS Quick Tunnel forwarding to WALCOM's authenticated local server."""

    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self.public_base_url: str = ""
        self.last_error: str = ""
        self._lock = threading.Lock()

    @property
    def is_active(self) -> bool:
        return self._proc is not None and self._proc.poll() is None and bool(self.public_base_url)

    def start(
        self,
        local_port: int,
        on_ready: Callable[[str], None] | None = None,
        on_status: Callable[[str], None] | None = None,
    ) -> None:
        self.stop()

        def _worker() -> None:
            try:
                exe = ensure_cloudflared(on_status=on_status)
                if on_status:
                    on_status("Opening encrypted internet tunnel...")
                proc = subprocess.Popen(
                    [str(exe), "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{local_port}"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=CREATE_NO_WINDOW,
                )
                with self._lock:
                    self._proc = proc
                assert proc.stdout is not None
                for line in proc.stdout:
                    m = _TRYCF_RE.search(line)
                    if m and not self.public_base_url:
                        self.public_base_url = m.group(0).rstrip("/")
                        if on_ready:
                            on_ready(self.public_base_url)
            except Exception as e:
                self.last_error = str(e)
                if on_status:
                    on_status(f"Tunnel error: {e}")

        threading.Thread(target=_worker, name="walcom-cf-tunnel", daemon=True).start()

    def stop(self) -> None:
        with self._lock:
            p = self._proc
            self._proc = None
            self.public_base_url = ""
        if p is not None and p.poll() is None:
            try:
                p.terminate()
                p.wait(timeout=3)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass


class TelegramRemoteBridge:
    """Optional outbound-only Telegram Bot remote (works behind strict corporate/campus NAT)."""

    def __init__(self, on_command: Callable[[str], None]) -> None:
        self._on_command = on_command
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._offset = 0

    def start_if_configured(self) -> None:
        s = Settings.load()
        if not s.telegram_bot_token or not s.telegram_allowed_chat_id.strip():
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._poll_loop, name="walcom-tg-bridge", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def send_reply(self, text: str) -> None:
        s = Settings.load()
        tok = s.telegram_bot_token
        cid = s.telegram_allowed_chat_id.strip()
        if not tok or not cid or not text.strip():
            return
        try:
            with httpx.Client(timeout=8.0) as client:
                client.post(
                    f"https://api.telegram.org/bot{tok}/sendMessage",
                    json={"chat_id": cid, "text": text[:3800]},
                )
        except Exception:
            pass

    def _poll_loop(self) -> None:
        while not self._stop.is_set():
            s = Settings.load()
            tok = s.telegram_bot_token
            allowed = s.telegram_allowed_chat_id.strip()
            if not tok or not allowed:
                break
            try:
                with httpx.Client(timeout=25.0) as client:
                    r = client.get(
                        f"https://api.telegram.org/bot{tok}/getUpdates",
                        params={"offset": self._offset, "timeout": 18},
                    )
                    r.raise_for_status()
                    updates = r.json().get("result") or []
                for upd in updates:
                    self._offset = max(self._offset, int(upd["update_id"]) + 1)
                    msg = upd.get("message") or {}
                    chat_id = str((msg.get("chat") or {}).get("id") or "")
                    txt = str(msg.get("text") or "").strip()
                    if chat_id == allowed and txt:
                        self._on_command(txt)
            except Exception:
                time.sleep(4.0)
