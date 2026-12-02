"""Window management: maximise, minimise, snap, move between monitors, desktop."""
from __future__ import annotations

import time

import win32con
import win32gui

from . import winapi
from .base import ask, done, failed, tool, unverified

ACTIONS = ["maximize", "minimize", "restore", "close", "snap_left", "snap_right",
           "snap_top_left", "snap_top_right", "snap_bottom_left", "snap_bottom_right",
           "move_to_next_monitor", "show_desktop", "next_window", "fullscreen"]

VK_WIN, VK_SHIFT, VK_ALT = 0x5B, 0x10, 0x12
VK_LEFT, VK_RIGHT, VK_UP, VK_DOWN, VK_D, VK_TAB, VK_F11 = 0x25, 0x27, 0x26, 0x28, 0x44, 0x09, 0x7A


def _resolve(app: str) -> winapi.Win | None:
    if app:
        m = winapi.find_windows(app)
        return m[0] if m else None
    return winapi.target_window()


@tool("window_control",
      "Control a window. Leave 'app' empty to act on the window the user is working in. "
      "Actions: " + ", ".join(ACTIONS) + ".",
      params={"action": {"type": "string", "enum": ACTIONS},
              "app": {"type": "string", "description": "Optional app/window name; empty = current window"}},
      required=("action",))
def window_control(action: str, app: str = ""):
    action = action.strip().lower()
    if action not in ACTIONS:
        return ask(f"Unknown window action '{action}'.")

    if action == "show_desktop":
        winapi.press_combo([VK_WIN, VK_D])
        return unverified("Toggled the desktop (Win+D). Say it again to bring the windows back.")
    if action == "next_window":
        winapi.press_combo([VK_ALT, VK_TAB])
        time.sleep(0.2)
        fg = winapi.foreground()
        return done(f"Switched to {fg.title}." if fg else "Switched window.")

    w = _resolve(app)
    if w is None:
        return ask(f"No open window matches '{app}'." if app else "I can't tell which window you mean.")
    h = w.hwnd

    if action == "maximize":
        win32gui.ShowWindow(h, win32con.SW_MAXIMIZE)
        time.sleep(0.2)
        return _check(win32gui.GetWindowPlacement(h)[1] == win32con.SW_SHOWMAXIMIZED, f"Maximised {w.title}.")
    if action == "minimize":
        win32gui.ShowWindow(h, win32con.SW_MINIMIZE)
        time.sleep(0.2)
        return _check(bool(win32gui.IsIconic(h)), f"Minimised {w.title}.")
    if action == "restore":
        win32gui.ShowWindow(h, win32con.SW_RESTORE)
        time.sleep(0.2)
        return _check(not win32gui.IsIconic(h), f"Restored {w.title}.")
    if action == "close":
        win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
        for _ in range(15):
            time.sleep(0.2)
            if not win32gui.IsWindow(h) or not win32gui.IsWindowVisible(h):
                return done(f"Closed {w.title}.")
        return unverified(f"Asked {w.title} to close; it may be asking to save.")

    # Snapping and monitor moves use Windows' own shortcuts on the focused window.
    if not winapi.bring_to_front(h):
        return failed(f"Couldn't focus {w.title} to move it.")
    before = win32gui.GetWindowRect(h)
    seq = {
        "snap_left": [[VK_WIN, VK_LEFT]],
        "snap_right": [[VK_WIN, VK_RIGHT]],
        "snap_top_left": [[VK_WIN, VK_LEFT], [VK_WIN, VK_UP]],
        "snap_top_right": [[VK_WIN, VK_RIGHT], [VK_WIN, VK_UP]],
        "snap_bottom_left": [[VK_WIN, VK_LEFT], [VK_WIN, VK_DOWN]],
        "snap_bottom_right": [[VK_WIN, VK_RIGHT], [VK_WIN, VK_DOWN]],
        "move_to_next_monitor": [[VK_WIN, VK_SHIFT, VK_RIGHT]],
        "fullscreen": [[VK_F11]],
    }[action]
    for combo in seq:
        winapi.press_combo(combo)
        time.sleep(0.25)
    # Snap Assist may pop up a picker for the other half; Esc dismisses it.
    if action.startswith("snap"):
        time.sleep(0.2)
        fg = winapi.foreground()
        if fg and fg.hwnd != h:
            winapi.press_combo([0x1B])
    after = win32gui.GetWindowRect(h) if win32gui.IsWindow(h) else before
    nice = action.replace("_", " ")
    if after != before:
        return done(f"{nice.capitalize()}: {w.title}.")
    return unverified(f"Sent {nice} to {w.title}, but its position didn't change "
                      "(it may already be there, or the app ignores snapping).")


def _check(ok: bool, msg: str):
    return done(msg) if ok else unverified(msg.replace(".", "") + " was requested but I couldn't confirm it.")
