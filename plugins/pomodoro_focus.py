"""Pomodoro Focus Timer plugin — built-in example proving single-file plugin extensibility."""
from __future__ import annotations

from walcom.plugins import plugin_tool
from walcom.routines import ROUTINES
from walcom.tools.base import ask, done

PLUGIN_VERSION = "1.0.0"
PLUGIN_DESCRIPTION = "Voice-controlled Pomodoro focus timer using WALCOM reminders."


@plugin_tool(
    "start_focus_timer",
    "Start a Pomodoro focus session (default 25 minutes) and announce when it's time for a break.",
    params={
        "minutes": {"type": "integer", "description": "Focus duration in minutes (5–120, default 25)"},
        "task_label": {"type": "string", "description": "Optional label for what you're focusing on"},
    },
)
def start_focus_timer(minutes: int = 25, task_label: str = ""):
    mins = int(minutes or 25)
    if not (1 <= mins <= 180):
        return ask("Choose a focus duration between 1 and 180 minutes.")
    subject = f" ({task_label.strip()})" if task_label.strip() else ""
    msg = f"Focus session complete{subject}! Time to take a 5-minute break."
    r = ROUTINES.add_reminder_in(mins, msg)
    return done(f"Started a {mins}-minute focus timer{subject}.", {"reminder_id": r.id, "minutes": mins})
