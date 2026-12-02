"""Global Ctrl+Space hotkey listener on Windows.

Polls GetAsyncKeyState every 25 ms on a daemon thread instead of installing a
low-level keyboard hook (WH_KEYBOARD_LL): a Python GC pause inside a hook
stalls keyboard input across the whole OS, whereas polling never touches
other apps' message queues and needs no administrator rights.
"""
from __future__ import annotations

import ctypes
import sys
import threading
import time
from typing import Callable

VK_CONTROL = 0x11
VK_SPACE = 0x20


class GlobalHotkey:
    """Watches Ctrl+Space globally and fires on_press / on_release edges."""

    def __init__(
        self,
        on_press: Callable[[], None],
        on_release: Callable[[], None] | None = None,
    ) -> None:
        self._on_press = on_press
        self._on_release = on_release
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._down = False

    @property
    def is_pressed(self) -> bool:
        return self._down

    def start(self) -> None:
        if sys.platform != "win32" or (self._thread and self._thread.is_alive()):
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="walcom-hotkey", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._down:
            self._down = False
            if self._on_release:
                try:
                    self._on_release()
                except Exception:
                    pass

    def _loop(self) -> None:
        get_key = ctypes.windll.user32.GetAsyncKeyState
        while not self._stop.is_set():
            ctrl = bool(get_key(VK_CONTROL) & 0x8000)
            space = bool(get_key(VK_SPACE) & 0x8000)
            pressed = ctrl and space
            if pressed and not self._down:
                self._down = True
                try:
                    self._on_press()
                except Exception:
                    pass
            elif not pressed and self._down:
                self._down = False
                if self._on_release:
                    try:
                        self._on_release()
                    except Exception:
                        pass
            time.sleep(0.025)
