"""Instant zero-LLM reflex command parser for unambiguous PC voice commands.

Serves two critical roles in Offline mode:
  1. Sub-10ms execution for clear single commands ('open notepad', 'set volume to 30',
     'maximize window', 'mute', 'undo that', 'show mouse grid') without waiting 2 s for
     CPU LLM inference.
  2. Built-in zero-dependency safety net when both the internet AND Ollama are down,
     so essential voice PC control STILL works 100% offline right out of the box!
"""
from __future__ import annotations

import re
from typing import Any


def match_reflex_command(text: str) -> tuple[str, dict[str, Any]] | None:
    """If `text` is a single unambiguous PC command, return (tool_name, args); else None."""
    raw = text.strip()
    if not raw or len(raw) > 120:
        return None
    # Multi-step conjunctions ("open notepad and type hello") go to the LLM so it chains them
    lower = raw.lower().strip(" .!?")
    if " and " in lower or " then " in lower:
        return None

    # 1. Undo
    if lower in ("undo", "undo that", "undo last action"):
        return ("undo_last_action", {})

    # 2. Time / date / system status
    if lower in ("what time is it", "what's the time", "time", "what is the date", "today's date"):
        return ("get_datetime", {})
    if lower in ("system status", "battery", "battery level", "cpu usage"):
        return ("system_status", {})

    # 3. Dictation mode
    if lower in ("start dictation", "dictation mode", "dictation on", "dictation mode on"):
        return ("set_dictation_mode", {"enabled": True})

    # 4. Mouse grid
    if lower in ("show grid", "show mouse grid", "mouse grid", "open grid"):
        return ("show_mouse_grid", {})
    if lower in ("hide grid", "hide mouse grid", "close grid"):
        return ("hide_mouse_grid", {})
    m = re.match(r"^(?:zoom|zoom in|zoom grid)\s+(?:cell\s+)?(\d{1,2})$", lower)
    if m:
        return ("zoom_mouse_grid", {"cell": int(m.group(1))})
    m = re.match(r"^(double click|right click|click)\s+(?:grid\s+|cell\s+)?(\d{1,2})$", lower)
    if m:
        act_map = {"click": "left_click", "double click": "double_click", "right click": "right_click"}
        return ("click_mouse_grid", {"cell": int(m.group(2)), "action": act_map[m.group(1)]})

    # 5. Volume & Mute
    if lower in ("mute", "mute audio", "mute speakers", "mute volume"):
        return ("mute", {"state": "mute"})
    if lower in ("unmute", "unmute audio", "unmute speakers", "unmute volume"):
        return ("mute", {"state": "unmute"})
    m = re.match(r"^(?:set\s+)?volume\s+(?:to\s+)?(\d{1,3})%?$", lower)
    if m:
        return ("set_volume", {"level": int(m.group(1))})
    m = re.match(r"^(?:turn\s+)?volume\s+(up|down)(?:\s+(?:by\s+)?(\d{1,3})%?)?$", lower)
    if m:
        amt = int(m.group(2)) if m.group(2) else 10
        return ("change_volume", {"amount": amt if m.group(1) == "up" else -amt})

    # 6. Brightness
    m = re.match(r"^(?:set\s+)?brightness\s+(?:to\s+)?(\d{1,3})%?$", lower)
    if m:
        return ("set_brightness", {"level": int(m.group(1))})

    # 7. Media playback & direct YouTube playback
    m = re.match(r"^play\s+(.+?)\s+on\s+youtube$", raw.strip(" .!?"), flags=re.IGNORECASE)
    if m and m.group(1).strip():
        return ("play_youtube", {"query": m.group(1).strip()})
    if lower in ("next topic", "advance topic"):
        return ("advance_study_topic", {"direction": "next"})
    if lower in ("previous topic", "prior topic"):
        return ("advance_study_topic", {"direction": "previous"})
    if lower in ("play", "pause", "play pause", "resume music", "pause music"):
        return ("media_control", {"action": "play_pause"})
    if lower in ("next track", "next song", "skip song", "skip track"):
        return ("media_control", {"action": "next"})
    if lower in ("previous track", "previous song"):
        return ("media_control", {"action": "previous"})

    # 8. Windows Dark / Light theme
    if lower in ("dark mode", "switch to dark mode", "enable dark mode", "turn on dark mode"):
        return ("set_windows_theme", {"mode": "dark"})
    if lower in ("light mode", "switch to light mode", "enable light mode", "turn on light mode"):
        return ("set_windows_theme", {"mode": "light"})

    # 9. Window controls
    win_map = {
        "maximize": "maximize",
        "maximize window": "maximize",
        "maximise window": "maximize",
        "minimize": "minimize",
        "minimize window": "minimize",
        "minimise window": "minimize",
        "restore window": "restore",
        "snap left": "snap_left",
        "snap window left": "snap_left",
        "snap right": "snap_right",
        "snap window right": "snap_right",
        "show desktop": "show_desktop",
        "next window": "next_window",
        "switch window": "next_window",
        "fullscreen": "fullscreen",
    }
    if lower in win_map:
        return ("window_control", {"action": win_map[lower]})

    # 10. Open / Close / Switch app & Type text
    m = re.match(r"^type\s+(.+)$", raw.strip(), flags=re.IGNORECASE)
    if m:
        return ("type_text", {"text": m.group(1)})

    m = re.match(r"^(?:open|launch|start)\s+([a-z0-9 .+\-_]{2,40})$", lower)
    if m and not any(w in m.group(1).split() for w in ("file", "folder", "website", "url", "grid", "dictation")):
        return ("open_app", {"name": m.group(1).strip()})

    m = re.match(r"^close\s+([a-z0-9 .+\-_]{2,40})$", lower)
    if m and m.group(1).strip() not in ("window", "this window", "grid"):
        return ("close_app", {"name": m.group(1).strip()})

    m = re.match(r"^switch\s+to\s+([a-z0-9 .+\-_]{2,40})$", lower)
    if m:
        return ("switch_to_app", {"name": m.group(1).strip()})

    m = re.match(r"^click\s+([a-z0-9 .+\-_]{1,40})$", lower)
    if m:
        return ("click_element", {"name": m.group(1).strip()})

    # 11. Power (still goes through Gate, so shutdown/restart/sleep get full user confirmation!)
    if lower in ("lock pc", "lock computer", "lock screen"):
        return ("lock_pc", {})
    if lower in ("sleep pc", "sleep computer", "put computer to sleep"):
        return ("sleep_pc", {})
    if lower in ("shut down pc", "shutdown pc", "shut down computer", "shutdown computer"):
        return ("shutdown_pc", {"delay_seconds": 60})
    if lower in ("restart pc", "restart computer", "reboot computer"):
        return ("restart_pc", {"delay_seconds": 60})
    if lower in ("cancel shutdown", "abort shutdown"):
        return ("cancel_shutdown", {})

    return None
