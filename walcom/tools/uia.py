"""Windows UI Automation ("click by name") and direct mouse control tools.

Uses the native Windows IUIAutomation COM interface (UIAutomationCore.dll) via
comtypes so WALCOM can inspect buttons, links, tabs, menus, checkboxes, and
text fields in any standard Windows, browser, or Electron app and click or
fill them by spoken name.
"""
from __future__ import annotations

import difflib
import time
from dataclasses import dataclass
from typing import Any

from . import winapi
from .base import ask, done, failed, tool, unverified

# Standard UIA ControlType IDs
CONTROL_TYPES: dict[int, str] = {
    50000: "button",
    50002: "checkbox",
    50003: "combobox",
    50004: "edit",
    50005: "hyperlink",
    50007: "listitem",
    50009: "menu",
    50011: "menuitem",
    50013: "radiobutton",
    50015: "slider",
    50019: "tabitem",
    50024: "treeitem",
    50031: "splitbutton",
}


@dataclass
class UIElement:
    name: str
    control_type: str
    left: int
    top: int
    right: int
    bottom: int
    raw: Any

    @property
    def center(self) -> tuple[int, int]:
        return (self.left + self.right) // 2, (self.top + self.bottom) // 2

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    def describe(self) -> dict[str, Any]:
        cx, cy = self.center
        return {"name": self.name, "type": self.control_type, "x": cx, "y": cy}


def _get_uia():
    import comtypes
    import comtypes.client

    try:
        comtypes.CoInitialize()
    except OSError:
        pass
    mod = comtypes.client.GetModule("UIAutomationCore.dll")
    uia = comtypes.client.CreateObject(
        "{ff48dba4-60ef-4201-aa87-54103eef594e}", interface=mod.IUIAutomation
    )
    return uia, mod


def scan_window_elements(hwnd: int, max_items: int = 200) -> list[UIElement]:
    """Return visible, enabled interactive elements inside hwnd."""
    uia, mod = _get_uia()
    root = uia.ElementFromHandle(hwnd)
    walker = uia.ControlViewWalker

    out: list[UIElement] = []
    queue = [root]
    visited = 0

    while queue and len(out) < max_items and visited < 900:
        cur = queue.pop(0)
        visited += 1
        try:
            ctype = int(cur.CurrentControlType)
            if ctype in CONTROL_TYPES and cur.CurrentIsEnabled and not cur.CurrentIsOffscreen:
                name = (cur.CurrentName or "").strip()
                rect = cur.CurrentBoundingRectangle
                w = int(rect.right) - int(rect.left)
                h = int(rect.bottom) - int(rect.top)
                if name and w >= 4 and h >= 4:
                    out.append(
                        UIElement(
                            name=name[:120],
                            control_type=CONTROL_TYPES[ctype],
                            left=int(rect.left),
                            top=int(rect.top),
                            right=int(rect.right),
                            bottom=int(rect.bottom),
                            raw=cur,
                        )
                    )
        except Exception:
            pass

        # Enqueue children
        try:
            child = walker.GetFirstChildElement(cur)
            while child is not None:
                queue.append(child)
                child = walker.GetNextSiblingElement(child)
        except Exception:
            pass

    return out


def match_elements(
    elements: list[UIElement],
    query: str,
    control_type: str = "",
) -> list[UIElement]:
    q = winapi.norm(query)
    if not q:
        return []
    ct_filter = control_type.strip().lower()
    pool = [e for e in elements if not ct_filter or e.control_type == ct_filter] or elements

    scored: list[tuple[int, UIElement]] = []
    for e in pool:
        en = winapi.norm(e.name)
        if not en:
            continue
        score = 0
        if en == q:
            score = 100
        elif en.startswith(q + " ") or en.startswith(q):
            score = 88
        elif q in en.split():
            score = 80
        elif len(q) >= 3 and q in en:
            score = 68
        else:
            ratio = difflib.SequenceMatcher(None, q, en).ratio()
            if ratio >= 0.74:
                score = int(ratio * 60)
        if score:
            scored.append((score, e))

    scored.sort(key=lambda item: (-item[0], len(item[1].name)))
    if not scored:
        return []
    top = scored[0][0]
    # Keep close ties so index=2 ("the second Send button") works cleanly
    return [e for s, e in scored if s >= max(60, top - 8)]


def _resolve_target_win(app: str) -> winapi.Win | None:
    if app.strip():
        found = winapi.find_windows(app)
        return found[0] if found else None
    return winapi.target_window()


@tool(
    "inspect_window_elements",
    "List clickable buttons, links, tabs, menus, checkboxes, and input fields in the active (or named) window. "
    "Use this when you aren't sure what a button or field is called before calling click_element.",
    params={
        "app": {"type": "string", "description": "Optional app/window name; empty = current window"},
        "filter_text": {"type": "string", "description": "Optional word to filter element names by"},
    },
)
def inspect_window_elements(app: str = "", filter_text: str = ""):
    w = _resolve_target_win(app)
    if w is None:
        return ask(f"No open window matches '{app}'." if app else "There is no active window to inspect.")
    try:
        elems = scan_window_elements(w.hwnd)
    except Exception as e:
        return failed(f"Couldn't inspect '{w.title}': {e}")

    if filter_text.strip():
        ft = winapi.norm(filter_text)
        elems = [el for el in elems if ft in winapi.norm(el.name) or ft == el.control_type]

    return done(
        f"Found {len(elems)} interactive element(s) in {w.title}.",
        {"window": w.title, "elements": [el.describe() for el in elems[:80]]},
    )


@tool(
    "click_element",
    "Click a button, link, tab, menu item, checkbox, or other UI control BY NAME in the current (or named) app — "
    "e.g. 'Save', 'Send', 'New tab', 'Downloads', 'Settings'. Prefer this over raw coordinates.",
    params={
        "name": {"type": "string", "description": "Visible label/name of the button, link, tab, or control"},
        "app": {"type": "string", "description": "Optional app/window name; empty = active window"},
        "control_type": {
            "type": "string",
            "description": "Optional filter: button, hyperlink, tabitem, menuitem, edit, checkbox, listitem",
        },
        "click_type": {
            "type": "string",
            "enum": ["left", "double", "right"],
            "description": "Default left",
        },
        "index": {
            "type": "integer",
            "description": "1-based match index when multiple elements share a name (default 1)",
        },
    },
    required=("name",),
)
def click_element(
    name: str,
    app: str = "",
    control_type: str = "",
    click_type: str = "left",
    index: int = 1,
):
    w = _resolve_target_win(app)
    if w is None:
        return ask(f"No open window matches '{app}'." if app else "No active window to click in.")

    winapi.bring_to_front(w.hwnd)
    try:
        elems = scan_window_elements(w.hwnd)
    except Exception as e:
        return failed(f"UI Automation couldn't read '{w.title}': {e}")

    matches = match_elements(elems, name, control_type)
    if not matches:
        sample = ", ".join(dict.fromkeys(el.name for el in elems[:15]))
        hint = f" Visible controls include: {sample}." if sample else " This app exposes few named controls — try show_mouse_grid or describe_screen."
        return ask(f"Couldn't find '{name}' in {w.title}.{hint}")

    idx = max(1, int(index or 1)) - 1
    if idx >= len(matches):
        return ask(f"Only {len(matches)} control(s) matched '{name}' in {w.title}.")
    chosen = matches[idx]
    cx, cy = chosen.center
    ctype = (click_type or "left").lower()
    winapi.mouse_click(
        button="right" if ctype == "right" else "left",
        x=cx,
        y=cy,
        double=(ctype == "double"),
    )
    return done(
        f"Clicked {chosen.control_type} '{chosen.name}' in {w.title}.",
        chosen.describe(),
    )


@tool(
    "set_element_text",
    "Click a named input box / search bar / text field (e.g. 'Search', 'Address and search bar', 'File name') "
    "and type text into it.",
    params={
        "name": {"type": "string", "description": "Name of the input box"},
        "text": {"type": "string", "description": "Text to enter"},
        "app": {"type": "string", "description": "Optional app/window name; empty = active window"},
        "clear_first": {"type": "boolean", "description": "Select all and replace existing text (default true)"},
        "press_enter": {"type": "boolean", "description": "Press Enter after typing"},
    },
    required=("name", "text"),
)
def set_element_text(
    name: str,
    text: str,
    app: str = "",
    clear_first: bool = True,
    press_enter: bool = False,
):
    w = _resolve_target_win(app)
    if w is None:
        return ask(f"No open window matches '{app}'." if app else "No active window found.")
    winapi.bring_to_front(w.hwnd)
    try:
        elems = scan_window_elements(w.hwnd)
    except Exception as e:
        return failed(f"Couldn't inspect '{w.title}': {e}")

    matches = match_elements(elems, name, "edit") or match_elements(elems, name, "combobox") or match_elements(elems, name)
    if not matches:
        return ask(f"Couldn't find an input field named '{name}' in {w.title}.")

    chosen = matches[0]
    cx, cy = chosen.center
    winapi.mouse_click("left", cx, cy)
    time.sleep(0.08)
    if clear_first:
        winapi.press_combo([0x11, ord("A")])
        time.sleep(0.04)
    winapi.type_unicode(text)
    if press_enter:
        winapi.press_combo([0x0D])
    return done(f"Typed into '{chosen.name}' in {w.title}.", chosen.describe())


MOUSE_ACTIONS = [
    "click",
    "double_click",
    "right_click",
    "middle_click",
    "move",
    "drag",
    "scroll_down",
    "scroll_up",
    "scroll_left",
    "scroll_right",
]


@tool(
    "mouse_action",
    "Control the mouse cursor directly: click, double_click, right_click, move, drag, or scroll (scroll_down, scroll_up, scroll_left, scroll_right). "
    "Leave x/y empty to click or scroll at the current cursor position.",
    params={
        "action": {"type": "string", "enum": MOUSE_ACTIONS},
        "x": {"type": "integer", "description": "Screen X pixel coordinate (optional)"},
        "y": {"type": "integer", "description": "Screen Y pixel coordinate (optional)"},
        "end_x": {"type": "integer", "description": "Drag destination X (for action='drag')"},
        "end_y": {"type": "integer", "description": "Drag destination Y (for action='drag')"},
        "scroll_notches": {"type": "integer", "description": "Wheel notches to scroll (default 5)"},
    },
    required=("action",),
)
def mouse_action(
    action: str,
    x: int | None = None,
    y: int | None = None,
    end_x: int | None = None,
    end_y: int | None = None,
    scroll_notches: int = 5,
):
    act = action.strip().lower()
    if act not in MOUSE_ACTIONS:
        return ask(f"Unknown mouse action '{action}'.")

    if act == "move":
        if x is None or y is None:
            return ask("Provide x and y coordinates to move the mouse.")
        gx, gy = winapi.move_mouse(x, y)
        return done(f"Moved cursor to ({gx}, {gy}).", {"x": gx, "y": gy})

    if act == "drag":
        sx, sy = (x, y) if (x is not None and y is not None) else winapi.cursor_pos()
        if end_x is None or end_y is None:
            return ask("Provide end_x and end_y to drag.")
        gx, gy = winapi.mouse_drag(sx, sy, end_x, end_y)
        return unverified(f"Dragged from ({sx}, {sy}) to ({gx}, {gy}).")

    if act.startswith("scroll_"):
        winapi.ensure_external_focus()
        if x is not None and y is not None:
            winapi.move_mouse(x, y)
        n = max(1, min(int(scroll_notches or 5), 50))
        if act == "scroll_down":
            winapi.mouse_scroll(-n, horizontal=False)
        elif act == "scroll_up":
            winapi.mouse_scroll(n, horizontal=False)
        elif act == "scroll_left":
            winapi.mouse_scroll(-n, horizontal=True)
        elif act == "scroll_right":
            winapi.mouse_scroll(n, horizontal=True)
        return unverified(f"Scrolled {act.replace('scroll_', '')} {n} notches.")

    btn_map = {
        "click": ("left", False),
        "double_click": ("left", True),
        "right_click": ("right", False),
        "middle_click": ("middle", False),
    }
    btn, dbl = btn_map[act]
    gx, gy = winapi.mouse_click(btn, x=x, y=y, double=dbl)
    return unverified(f"{act.replace('_', ' ').capitalize()} at ({gx}, {gy}).", {"x": gx, "y": gy})
