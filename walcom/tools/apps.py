"""Open, close, switch to and list applications."""
from __future__ import annotations

import difflib
import json
import os
import subprocess
import threading
import time
from pathlib import Path

import win32con
import win32gui

from . import winapi
from .base import Risk, ask, done, failed, tool, unverified

CREATE_NO_WINDOW = 0x08000000

# Names people say that map to a fixed Windows command.
SYSTEM_APPS = {
    "notepad": "notepad.exe", "calculator": "calc.exe", "calc": "calc.exe",
    "paint": "mspaint.exe", "command prompt": "cmd.exe", "cmd": "cmd.exe",
    "powershell": "powershell.exe", "terminal": "wt.exe", "windows terminal": "wt.exe",
    "task manager": "taskmgr.exe", "file explorer": "explorer.exe", "explorer": "explorer.exe",
    "files": "explorer.exe", "my files": "explorer.exe", "settings": "ms-settings:",
    "windows settings": "ms-settings:", "control panel": "control.exe",
    "camera": "microsoft.windows.camera:", "microsoft store": "ms-windows-store:",
    "store": "ms-windows-store:", "clock": "ms-clock:", "alarms": "ms-clock:",
    "snipping tool": "ms-screenclip:", "character map": "charmap.exe",
    "on screen keyboard": "osk.exe", "magnifier": "magnify.exe", "narrator": "narrator.exe",
    "device manager": "devmgmt.msc", "disk management": "diskmgmt.msc",
}

# Start-menu entries that are never what someone means by "open X".
_JUNK = ("uninstall", "readme", "read me", "release notes", "documentation", "help",
         "website", "license", "manual", "support", "what's new", "repair")


# ═══════════════════════════════════════════════════════ app catalog ══
class Catalog:
    """Everything in the Start menu (desktop apps AND Store apps), name -> launch target."""

    def __init__(self) -> None:
        self._items: dict[str, str] = {}
        self._loaded = threading.Event()
        self._lock = threading.Lock()

    def load_async(self) -> None:
        threading.Thread(target=self._load, name="walcom-app-catalog", daemon=True).start()

    def items(self) -> dict[str, str]:
        if not self._loaded.is_set():
            self._load()
        return self._items

    def _load(self) -> None:
        with self._lock:
            if self._loaded.is_set():
                return
            items: dict[str, str] = {}
            try:
                out = subprocess.run(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                     "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                     "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"],
                    capture_output=True, text=True, encoding="utf-8", timeout=25,
                    creationflags=CREATE_NO_WINDOW)
                data = json.loads(out.stdout or "[]")
                if isinstance(data, dict):
                    data = [data]
                for d in data:
                    name, appid = d.get("Name"), d.get("AppID")
                    if name and appid:
                        items[name] = "shell:AppsFolder\\" + appid
            except Exception:
                pass
            # Shortcut scan — catches anything Get-StartApps missed or if it failed.
            for root in (os.environ.get("ProgramData", ""), os.environ.get("APPDATA", "")):
                base = Path(root) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
                if base.is_dir():
                    for lnk in base.rglob("*.lnk"):
                        items.setdefault(lnk.stem, str(lnk))
            self._items = {k: v for k, v in items.items()
                           if not any(j in k.lower() for j in _JUNK)}
            self._loaded.set()

    def match(self, query: str) -> tuple[str | None, list[str]]:
        """Best matching app name and up to three alternatives."""
        names = list(self.items())
        q = winapi.norm(query)
        if not q:
            return None, []
        normed = {n: winapi.norm(n) for n in names}
        exact = [n for n in names if normed[n] == q]
        if exact:
            return exact[0], []
        groups = [
            [n for n in names if normed[n].startswith(q + " ") or normed[n].startswith(q)],
            [n for n in names if q in normed[n].split()],
            [n for n in names if len(q) >= 4 and q in normed[n]],
            [n for n in names if len(q) >= 4 and q.replace(" ", "") in normed[n].replace(" ", "")],
        ]
        for g in groups:
            if g:
                g.sort(key=lambda n: (len(n), n))
                return g[0], g[1:4]
        inv = {v: k for k, v in normed.items()}
        close = difflib.get_close_matches(q, list(inv), n=4, cutoff=0.72)
        if close:
            best = [inv[c] for c in close]
            return best[0], best[1:]
        return None, []


CATALOG = Catalog()


def _launch(target: str) -> None:
    os.startfile(target)  # noqa: S606 — targets come from the Start menu / fixed table


def _wait_for_new_window(before: set[int], name: str, timeout: float = 10.0):
    """Poll for a window that wasn't there before. Prefer one that matches the name."""
    deadline = time.time() + timeout
    fallback = None
    q = winapi.norm(name)
    while time.time() < deadline:
        for w in winapi.list_windows():
            if w.hwnd in before:
                continue
            title = winapi.norm(w.title)
            if any(tok in title or tok in w.exe for tok in q.split() if len(tok) >= 3):
                return w
            fallback = fallback or w
        if fallback and time.time() > deadline - timeout / 2:
            return fallback
        time.sleep(0.25)
    return fallback


@tool("open_app",
      "Open an application by name (e.g. 'chrome', 'word', 'calculator', 'settings', 'spotify'). "
      "If it is already running its window is brought to the front instead of opening a second copy, "
      "unless new_window is true.",
      params={"name": {"type": "string", "description": "App name as the user said it"},
              "new_window": {"type": "boolean", "description": "Force a new window/instance"}},
      required=("name",))
def open_app(name: str, new_window: bool = False):
    query = name.strip()
    key = winapi.norm(query)

    if not new_window:
        running = winapi.find_windows(query)
        if running:
            w = running[0]
            if winapi.bring_to_front(w.hwnd):
                return done(f"{w.title} was already open; brought it to the front.")
            return unverified(f"{w.title} is already open but Windows would not let me raise it.")

    before = {w.hwnd for w in winapi.list_windows()}
    label, target = None, None
    if key in SYSTEM_APPS:
        label, target = query, SYSTEM_APPS[key]
    else:
        best, alts = CATALOG.match(query)
        if best:
            label, target = best, CATALOG.items()[best]
    if target is None:
        # Last resort: things registered under App Paths (e.g. 'winword', 'chrome').
        try:
            _launch(query)
            label, target = query, query
        except OSError:
            _best, alts = CATALOG.match(query)
            hint = f" Did you mean: {', '.join(alts)}?" if alts else ""
            return ask(f"I couldn't find an app called '{query}' on this PC.{hint}")

    try:
        if target != query:
            _launch(target)
    except OSError as e:
        return failed(f"Windows refused to start {label}: {e.strerror or e}")

    if target.startswith("ms-") or target.endswith(".msc"):
        time.sleep(0.5)  # hosted apps (Settings, consoles) take a moment to create a window
    w = _wait_for_new_window(before, label or query)
    if w:
        winapi.bring_to_front(w.hwnd)
        return done(f"Opened {label}.", {"window": w.title})
    return unverified(f"Asked Windows to open {label}, but no new window appeared yet. "
                      "It may still be loading or may have opened in the tray.")


@tool("close_app",
      "Close an application or window by name. Asks the app politely (like clicking X), so it "
      "can offer to save unsaved work. Never force-kills.",
      params={"name": {"type": "string", "description": "App or window name"},
              "all_windows": {"type": "boolean", "description": "Close every matching window, not just the best one"}},
      required=("name",))
def close_app(name: str, all_windows: bool = False):
    matches = winapi.find_windows(name)
    if not matches:
        open_now = ", ".join(sorted({w.title for w in winapi.list_windows()})[:12])
        return ask(f"No open window matches '{name}'. Open windows: {open_now or 'none'}.")
    targets = matches if all_windows else [matches[0]]
    for w in targets:
        win32gui.PostMessage(w.hwnd, win32con.WM_CLOSE, 0, 0)
    deadline = time.time() + 4
    remaining = targets
    while time.time() < deadline:
        remaining = [w for w in targets if win32gui.IsWindow(w.hwnd) and win32gui.IsWindowVisible(w.hwnd)]
        if not remaining:
            break
        time.sleep(0.2)
    closed = len(targets) - len(remaining)
    names = ", ".join(w.title for w in targets)
    if not remaining:
        return done(f"Closed {names}.")
    if closed:
        return unverified(f"Closed {closed} of {len(targets)} windows; the rest may be asking to save.")
    return unverified(f"Asked {names} to close, but it is still open — it may be asking whether to save.")


@tool("switch_to_app",
      "Bring an already-open app or window to the front (e.g. 'switch to chrome').",
      params={"name": {"type": "string", "description": "App or window name"}},
      required=("name",))
def switch_to_app(name: str):
    matches = winapi.find_windows(name)
    if not matches:
        return ask(f"'{name}' is not open. Should I open it?")
    w = matches[0]
    if winapi.bring_to_front(w.hwnd):
        return done(f"Switched to {w.title}.")
    return unverified(f"Tried to switch to {w.title}, but Windows kept another window in front.")


@tool("list_open_windows", "List the windows that are currently open, so you know what the user can switch to.")
def list_open_windows():
    wins = winapi.list_windows()
    fg = winapi.target_window()
    return done(f"{len(wins)} windows open.", {
        "windows": [w.describe() for w in wins],
        "active": fg.describe() if fg else None,
    })


@tool("list_installed_apps",
      "Search the apps installed on this PC (Start menu). Use when unsure of an app's exact name.",
      params={"search": {"type": "string", "description": "Optional text to filter by"}})
def list_installed_apps(search: str = ""):
    names = sorted(CATALOG.items())
    if search:
        q = winapi.norm(search)
        names = [n for n in names if q in winapi.norm(n)] or [CATALOG.match(search)[0] or ""]
        names = [n for n in names if n]
    return done(f"{len(names)} apps found.", {"apps": names[:60]})
