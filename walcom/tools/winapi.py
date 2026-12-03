"""Thin Windows helpers shared by the tools: windows, focus, keyboard input."""
from __future__ import annotations

import ctypes
import os
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass

import psutil
import win32con
import win32gui
import win32process

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")

OWN_PID = os.getpid()

# ═════════════════════════════════════════════════════════════════ windows ══
_SKIP_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                 "Windows.UI.Core.CoreWindow"}
_exe_cache: dict[int, str] = {}


@dataclass
class Win:
    hwnd: int
    title: str
    pid: int
    exe: str          # lower-case file name without .exe, e.g. "chrome"

    def describe(self) -> str:
        return f"{self.title} ({self.exe})"


def _exe_name(pid: int) -> str:
    name = _exe_cache.get(pid)
    if name is None:
        try:
            name = psutil.Process(pid).name().lower()
            if name.endswith(".exe"):
                name = name[:-4]
        except Exception:
            name = ""
        if len(_exe_cache) > 2000:
            _exe_cache.clear()
        _exe_cache[pid] = name
    return name


def _is_cloaked(hwnd: int) -> bool:
    val = ctypes.c_int(0)
    try:
        dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        return False
    return val.value != 0


def is_app_window(hwnd: int) -> bool:
    if not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd):
        return False
    if not win32gui.GetWindowText(hwnd):
        return False
    if win32gui.GetWindow(hwnd, win32con.GW_OWNER):
        return False
    ex = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
    if ex & win32con.WS_EX_TOOLWINDOW:
        return False
    if win32gui.GetClassName(hwnd) in _SKIP_CLASSES:
        return False
    return not _is_cloaked(hwnd)


def window_info(hwnd: int) -> Win:
    _tid, pid = win32process.GetWindowThreadProcessId(hwnd)
    return Win(hwnd, win32gui.GetWindowText(hwnd), pid, _exe_name(pid))


def list_windows(include_own: bool = False) -> list[Win]:
    out: list[Win] = []

    def cb(hwnd, _):
        try:
            if is_app_window(hwnd):
                w = window_info(hwnd)
                if include_own or w.pid != OWN_PID:
                    out.append(w)
        except Exception:
            pass
        return True

    win32gui.EnumWindows(cb, None)
    return out


# Spoken names that don't look like the window title or exe name.
EXE_ALIASES = {
    "word": "winword", "microsoft word": "winword", "excel": "excel", "powerpoint": "powerpnt",
    "outlook": "outlook", "edge": "msedge", "microsoft edge": "msedge", "chrome": "chrome",
    "google chrome": "chrome", "firefox": "firefox", "file explorer": "explorer",
    "explorer": "explorer", "files": "explorer", "vs code": "code", "visual studio code": "code",
    "vscode": "code", "teams": "ms-teams", "spotify": "spotify", "whatsapp": "whatsapp",
    "command prompt": "cmd", "terminal": "windowsterminal", "task manager": "taskmgr",
    "notepad": "notepad", "paint": "mspaint", "calculator": "calculatorapp",
}


def norm(s: str) -> str:
    return " ".join("".join(c.lower() if c.isalnum() else " " for c in s).split())


def find_windows(query: str) -> list[Win]:
    """Windows whose title or exe matches a spoken app/window name, best first."""
    q = norm(query)
    if not q:
        return []
    exe_alias = EXE_ALIASES.get(q)
    scored: list[tuple[int, Win]] = []
    for w in list_windows():
        title = norm(w.title)
        score = 0
        if exe_alias and w.exe == exe_alias:
            score = 100
        elif w.exe == q.replace(" ", ""):
            score = 95
        elif title == q:
            score = 90
        elif title.endswith(" " + q) or title.startswith(q + " "):
            score = 80          # "Document1 - Word", "Calculator"
        elif len(q) >= 4 and q in title:
            score = 60
        elif len(q) >= 4 and q.replace(" ", "") in w.exe:
            score = 55
        if score:
            scored.append((score, w))
    scored.sort(key=lambda sw: -sw[0])
    return [w for _s, w in scored]


def foreground() -> Win | None:
    hwnd = win32gui.GetForegroundWindow()
    if not hwnd:
        return None
    try:
        return window_info(hwnd)
    except Exception:
        return None


def bring_to_front(hwnd: int) -> bool:
    """Raise a window the way clicking its taskbar button does. Returns verified."""
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        else:
            win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
        fg = win32gui.GetForegroundWindow()
        cur_tid = kernel32.GetCurrentThreadId()
        fg_tid = win32process.GetWindowThreadProcessId(fg)[0] if fg else 0
        attached = False
        if fg_tid and fg_tid != cur_tid:
            attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        try:
            win32gui.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(cur_tid, fg_tid, False)
        if win32gui.GetForegroundWindow() != hwnd:
            # Windows refuses foreground changes from background processes unless
            # the last input came from us; a lone ALT tap satisfies that rule.
            _key(0x12, False)
            _key(0x12, True)
            user32.SetForegroundWindow(hwnd)
        time.sleep(0.15)
        return win32gui.GetForegroundWindow() == hwnd
    except Exception:
        return False


# ── remember the last window the user was working in ─────────────────────
# Clicking the WALCOM window steals focus; typing must still go to the app the
# user meant, so a tiny poller remembers the last non-WALCOM foreground window.
_last_external: int = 0


def _track_foreground() -> None:
    global _last_external
    while True:
        try:
            hwnd = win32gui.GetForegroundWindow()
            if hwnd and is_app_window(hwnd):
                _tid, pid = win32process.GetWindowThreadProcessId(hwnd)
                if pid != OWN_PID:
                    _last_external = hwnd
        except Exception:
            pass
        time.sleep(0.3)


threading.Thread(target=_track_foreground, name="walcom-fg-tracker", daemon=True).start()


def target_window() -> Win | None:
    """The window the user means by 'this window': foreground, unless that's WALCOM."""
    fg = foreground()
    if fg and fg.pid != OWN_PID and is_app_window(fg.hwnd):
        return fg
    if _last_external and win32gui.IsWindow(_last_external):
        try:
            return window_info(_last_external)
        except Exception:
            return None
    return None


def ensure_external_focus() -> Win | None:
    """Make sure keystrokes go to the user's app, not to WALCOM."""
    fg = foreground()
    if fg and fg.pid != OWN_PID:
        return fg
    t = target_window()
    if t:
        bring_to_front(t.hwnd)
        return t
    return None


# ═══════════════════════════════════════════════════════════════ keyboard ══
ULONG_PTR = ctypes.c_size_t
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT

_EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5C, 0x6F,
             0xA3, 0xA5, 0x90, 0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3}


def _send(inputs: list[INPUT]) -> int:
    arr = (INPUT * len(inputs))(*inputs)
    return user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))


def _vk_input(vk: int, up: bool) -> INPUT:
    flags = (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED else 0)
    return INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(ki=KEYBDINPUT(vk, 0, flags, 0, 0)))


def _key(vk: int, up: bool) -> None:
    _send([_vk_input(vk, up)])


VK_NAMES: dict[str, int] = {
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "windows": 0x5B,
    "cmd": 0x5B, "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09,
    "space": 0x20, "spacebar": 0x20, "backspace": 0x08, "delete": 0x2E, "del": 0x2E,
    "insert": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21, "pgup": 0x21, "pagedown": 0x22,
    "pgdn": 0x22, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "capslock": 0x14,
    "printscreen": 0x2C, "prtsc": 0x2C, "menu": 0x5D, "apps": 0x5D,
    "plus": 0xBB, "equals": 0xBB, "minus": 0xBD, "comma": 0xBC, "period": 0xBE, "dot": 0xBE,
    "slash": 0xBF, "backslash": 0xDC, "semicolon": 0xBA, "quote": 0xDE, "backtick": 0xC0,
    "leftbracket": 0xDB, "rightbracket": 0xDD,
    "volumemute": 0xAD, "volumedown": 0xAE, "volumeup": 0xAF, "nexttrack": 0xB0,
    "prevtrack": 0xB1, "stop": 0xB2, "playpause": 0xB3,
}
for _i in range(1, 25):
    VK_NAMES[f"f{_i}"] = 0x6F + _i


def parse_combo(combo: str) -> list[int]:
    """'ctrl+shift+s' -> [VK_CONTROL, VK_SHIFT, 'S']. Raises ValueError on unknown keys."""
    parts = [p.strip().lower().replace(" ", "").replace("_", "") for p in combo.split("+")]
    parts = [p for p in parts if p]
    vks: list[int] = []
    for p in parts:
        if p in VK_NAMES:
            vks.append(VK_NAMES[p])
        elif len(p) == 1 and (p.isalpha() or p.isdigit()):
            vks.append(ord(p.upper()))
        elif len(p) == 1:
            res = user32.VkKeyScanW(ord(p))
            if res == -1 or res == 0xFFFF:
                raise ValueError(f"unknown key '{p}'")
            vks.append(res & 0xFF)
        else:
            raise ValueError(f"unknown key '{p}'")
    if not vks:
        raise ValueError("no keys given")
    return vks


def press_combo(vks: list[int]) -> None:
    downs = [_vk_input(vk, False) for vk in vks]
    ups = [_vk_input(vk, True) for vk in reversed(vks)]
    _send(downs + ups)


def type_unicode(text: str, delay: float = 0.004) -> int:
    """Type any text (any language, emoji) into the focused window."""
    sent = 0
    for ch in text:
        if ch == "\n":
            press_combo([0x0D])
        elif ch == "\t":
            press_combo([0x09])
        elif ch == "\r":
            continue
        else:
            units = ch.encode("utf-16-le")
            seq: list[INPUT] = []
            for i in range(0, len(units), 2):
                code = int.from_bytes(units[i:i + 2], "little")
                for up in (False, True):
                    seq.append(INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(
                        ki=KEYBDINPUT(0, code, KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0), 0, 0))))
            _send(seq)
        sent += 1
        if delay:
            time.sleep(delay)
    return sent


# ═══════════════════════════════════════════════════════════════════ mouse ══
INPUT_MOUSE = 0
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x01000
WHEEL_DELTA = 120


def screen_size() -> tuple[int, int]:
    return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))


def cursor_pos() -> tuple[int, int]:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return int(pt.x), int(pt.y)


def move_mouse(x: int, y: int) -> tuple[int, int]:
    w, h = screen_size()
    tx = max(0, min(int(x), max(0, w - 1)))
    ty = max(0, min(int(y), max(0, h - 1)))
    user32.SetCursorPos(tx, ty)
    time.sleep(0.02)
    return cursor_pos()


def _mouse_event(flags: int, data: int = 0) -> None:
    inp = INPUT(
        type=INPUT_MOUSE,
        u=_INPUTUNION(mi=MOUSEINPUT(0, 0, wintypes.DWORD(data & 0xFFFFFFFF), flags, 0, 0)),
    )
    _send([inp])


def mouse_click(
    button: str = "left",
    x: int | None = None,
    y: int | None = None,
    double: bool = False,
) -> tuple[int, int]:
    if x is not None and y is not None:
        move_mouse(x, y)
    btn = button.lower().strip()
    if btn == "right":
        down, up = MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
    elif btn == "middle":
        down, up = MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP
    else:
        down, up = MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP

    clicks = 2 if double else 1
    for i in range(clicks):
        _mouse_event(down)
        time.sleep(0.025)
        _mouse_event(up)
        if i + 1 < clicks:
            time.sleep(0.05)
    return cursor_pos()


def mouse_drag(start_x: int, start_y: int, end_x: int, end_y: int, steps: int = 14) -> tuple[int, int]:
    move_mouse(start_x, start_y)
    time.sleep(0.05)
    _mouse_event(MOUSEEVENTF_LEFTDOWN)
    steps = max(2, int(steps))
    for i in range(1, steps + 1):
        ix = round(start_x + (end_x - start_x) * (i / steps))
        iy = round(start_y + (end_y - start_y) * (i / steps))
        user32.SetCursorPos(ix, iy)
        time.sleep(0.012)
    _mouse_event(MOUSEEVENTF_LEFTUP)
    return cursor_pos()


def mouse_scroll(notches: int, horizontal: bool = False) -> None:
    delta = int(notches) * WHEEL_DELTA
    _mouse_event(MOUSEEVENTF_HWHEEL if horizontal else MOUSEEVENTF_WHEEL, delta)

