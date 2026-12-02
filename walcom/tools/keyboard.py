"""Typing and keyboard shortcuts into whatever app the user is working in."""
from __future__ import annotations

import time

from . import winapi
from .base import ask, done, failed, tool, unverified


@tool("type_text",
      "Type text into the app the user is working in, exactly as given (any language). "
      "Use for dictation, filling a search box, writing a message, etc. "
      "Newlines become Enter. Set press_enter to submit afterwards.",
      params={"text": {"type": "string", "description": "Exact text to type"},
              "press_enter": {"type": "boolean", "description": "Press Enter after typing"}},
      required=("text",))
def type_text(text: str, press_enter: bool = False):
    if len(text) > 5000:
        return ask("That's over 5000 characters; please split it up.")
    target = winapi.ensure_external_focus()
    if target is None:
        return failed("There's no app window to type into. Open or click one first.")
    time.sleep(0.1)
    winapi.type_unicode(text)
    if press_enter:
        winapi.press_combo([0x0D])
    # Keystrokes can't be read back from arbitrary apps, so this is honest 'unverified'
    # unless the window is still the one we aimed at (which is the best evidence we have).
    fg = winapi.foreground()
    where = target.title
    if fg and fg.hwnd == target.hwnd:
        return done(f"Typed {len(text)} characters into {where}.")
    return unverified(f"Typed into {where}, but focus moved during typing — check it landed.")


@tool("press_keys",
      "Press a key or keyboard shortcut in the current app, e.g. 'ctrl+s', 'alt+f4', 'enter', "
      "'ctrl+shift+t', 'win+e', 'f5', 'down'. Use key names joined by '+'. "
      "Set times to repeat (e.g. 'down' 5 times).",
      params={"keys": {"type": "string", "description": "Shortcut like 'ctrl+c'"},
              "times": {"type": "integer", "description": "How many times to press (default 1, max 50)"}},
      required=("keys",))
def press_keys(keys: str, times: int = 1):
    try:
        vks = winapi.parse_combo(keys)
    except ValueError as e:
        return ask(f"I don't know that key: {e}. Use names like ctrl, shift, alt, win, enter, f5, a-z.")
    times = max(1, min(int(times or 1), 50))
    target = winapi.ensure_external_focus()
    is_global = vks[0] == winapi.VK_NAMES["win"] or vks[0] in (0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3)
    if target is None and not is_global:
        return failed("There's no app window to send keys to.")
    time.sleep(0.05)
    for _ in range(times):
        winapi.press_combo(vks)
        time.sleep(0.04)
    where = f" in {target.title}" if target else ""
    rep = f" {times} times" if times > 1 else ""
    return unverified(f"Pressed {keys}{rep}{where}.")
