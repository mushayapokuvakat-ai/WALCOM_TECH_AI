"""Dictation Mode controller and voice editing commands.

When Dictation Mode is ON, spoken phrases go directly into whatever app the
user is working in (Word, Notepad, Gmail, WhatsApp, VS Code) without the LLM
talking back after every sentence. Spoken editing phrases ("new line",
"delete that", "select all", "stop dictation") act as instant commands.
"""
from __future__ import annotations

import re
from typing import Callable

from .tools import winapi
from .tools.base import done, tool

EXIT_PHRASES = {
    "stop dictation",
    "end dictation",
    "exit dictation",
    "dictation off",
    "dictation mode off",
    "command mode",
}

EXACT_COMMANDS: dict[str, str] = {
    "new line": "newline",
    "next line": "newline",
    "press enter": "newline",
    "new paragraph": "paragraph",
    "tab key": "tab",
    "delete that": "scratch",
    "scratch that": "scratch",
    "erase that": "scratch",
    "delete word": "del_word",
    "delete previous word": "del_word",
    "backspace": "backspace",
    "select all": "select_all",
    "undo": "undo",
    "undo that": "undo",
    "copy that": "copy",
    "cut that": "cut",
    "paste that": "paste",
    "save file": "save",
    "save document": "save",
}

INLINE_PUNCTUATION: list[tuple[str, str]] = [
    (r"\s*\bnew paragraph\b\s*", "\n\n"),
    (r"\s*\bnew line\b\s*", "\n"),
    (r"\s*\b(?:period|full stop)\b", "."),
    (r"\s*\bcomma\b", ","),
    (r"\s*\bquestion mark\b", "?"),
    (r"\s*\bexclamation (?:mark|point)\b", "!"),
    (r"\s*\bcolon\b", ":"),
    (r"\s*\bsemicolon\b", ";"),
    (r"\bopen quote\b\s*", '"'),
    (r"\s*\bclose quote\b", '"'),
]


def format_dictated_text(raw: str) -> str:
    text = raw.strip()
    for pat, repl in INLINE_PUNCTUATION:
        text = re.sub(pat, repl, text, flags=re.IGNORECASE)
    return text


class DictationController:
    def __init__(self) -> None:
        self.enabled: bool = False
        self._history_lengths: list[int] = []
        self._needs_leading_space: bool = False
        self._listener: Callable[[bool], None] | None = None

    def set_listener(self, fn: Callable[[bool], None] | None) -> None:
        self._listener = fn

    def set_enabled(self, enabled: bool) -> None:
        changed = self.enabled != bool(enabled)
        self.enabled = bool(enabled)
        if not self.enabled:
            self._history_lengths.clear()
            self._needs_leading_space = False
        if changed and self._listener:
            try:
                self._listener(self.enabled)
            except Exception:
                pass

    def handle_utterance(self, raw_text: str, type_fn: Callable[[str], int] | None = None) -> tuple[str, str]:
        """Process one spoken utterance while Dictation Mode is ON.

        Returns (kind, description) where kind is 'exit' | 'command' | 'typed' | 'noop'.
        """
        cleaned = " ".join(raw_text.strip().split())
        if not cleaned:
            return "noop", ""

        norm_cmd = winapi.norm(cleaned)
        if norm_cmd in EXIT_PHRASES:
            self.set_enabled(False)
            return "exit", "Dictation mode OFF — back to command mode."

        act = EXACT_COMMANDS.get(norm_cmd)
        if act is not None:
            if type_fn is None:
                winapi.ensure_external_focus()
            return "command", self._exec_command(act)

        formatted = format_dictated_text(cleaned)
        if not formatted:
            return "noop", ""

        if self._needs_leading_space and not formatted[0] in ".,?!:;)\n\t\"":
            formatted = " " + formatted

        writer = type_fn or self._default_type
        sent = writer(formatted)
        self._history_lengths.append(sent)
        if len(self._history_lengths) > 30:
            self._history_lengths.pop(0)
        self._needs_leading_space = not formatted.endswith(("\n", "\t", '"', "("))
        return "typed", f"Dictated: {formatted.strip()}"

    def _default_type(self, s: str) -> int:
        winapi.ensure_external_focus()
        return winapi.type_unicode(s)

    def _exec_command(self, act: str) -> str:
        VK_BACK, VK_CTRL, VK_ENTER, VK_TAB = 0x08, 0x11, 0x0D, 0x09
        if act == "newline":
            winapi.press_combo([VK_ENTER])
            self._history_lengths.append(1)
            self._needs_leading_space = False
            return "New line"
        if act == "paragraph":
            winapi.press_combo([VK_ENTER])
            winapi.press_combo([VK_ENTER])
            self._history_lengths.append(2)
            self._needs_leading_space = False
            return "New paragraph"
        if act == "tab":
            winapi.press_combo([VK_TAB])
            self._history_lengths.append(1)
            self._needs_leading_space = False
            return "Tab"
        if act == "scratch":
            n = self._history_lengths.pop() if self._history_lengths else 0
            for _ in range(n):
                winapi.press_combo([VK_BACK])
            self._needs_leading_space = bool(self._history_lengths)
            return f"Deleted last phrase ({n} chars)" if n else "Nothing to scratch"
        if act == "del_word":
            winapi.press_combo([VK_CTRL, VK_BACK])
            return "Deleted previous word"
        if act == "backspace":
            winapi.press_combo([VK_BACK])
            return "Backspace"
        if act == "select_all":
            winapi.press_combo([VK_CTRL, ord("A")])
            return "Selected all"
        if act == "undo":
            winapi.press_combo([VK_CTRL, ord("Z")])
            return "Undo (Ctrl+Z)"
        if act == "copy":
            winapi.press_combo([VK_CTRL, ord("C")])
            return "Copied selection"
        if act == "cut":
            winapi.press_combo([VK_CTRL, ord("X")])
            return "Cut selection"
        if act == "paste":
            winapi.press_combo([VK_CTRL, ord("V")])
            return "Pasted"
        if act == "save":
            winapi.press_combo([VK_CTRL, ord("S")])
            return "Saved (Ctrl+S)"
        return act


DICTATION = DictationController()


@tool(
    "set_dictation_mode",
    "Turn hands-free Dictation Mode ON or OFF. While ON, everything the user says is typed straight into "
    "their active app (with commands like 'new line', 'delete that', and 'stop dictation').",
    params={"enabled": {"type": "boolean", "description": "True to start dictating, false to return to command mode"}},
    required=("enabled",),
)
def set_dictation_mode(enabled: bool):
    DICTATION.set_enabled(bool(enabled))
    if DICTATION.enabled:
        return done("Dictation mode is ON. Speak to type; say 'stop dictation' to return to commands.")
    return done("Dictation mode is OFF.")
