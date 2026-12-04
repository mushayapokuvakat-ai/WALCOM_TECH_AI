"""Voice tools for smart reminders, recurring routines, morning briefing, and quiet hours."""
from __future__ import annotations

import datetime as dt

from ..routines import ROUTINES, WEEKDAYS
from .base import ask, done, failed, tool


@tool(
    "set_reminder",
    "Set a one-time spoken & visual reminder — either in N minutes ('remind me in 20 minutes to call Sam') "
    "or at a specific date/time ('2026-12-05T09:00').",
    params={
        "message": {"type": "string", "description": "What to remind the user about"},
        "in_minutes": {"type": "number", "description": "Minutes from now (e.g. 15)"},
        "at_iso": {"type": "string", "description": "Exact local ISO datetime 'YYYY-MM-DDTHH:MM' if not using in_minutes"},
    },
    required=("message",),
)
def set_reminder(message: str, in_minutes: float | None = None, at_iso: str = ""):
    msg = message.strip()
    if not msg:
        return ask("What should I remind you about?")
    if in_minutes is not None and float(in_minutes) > 0:
        r = ROUTINES.add_reminder_in(float(in_minutes), msg)
    elif at_iso.strip():
        try:
            parsed = dt.datetime.fromisoformat(at_iso.strip())
        except ValueError:
            return ask("Use ISO format 'YYYY-MM-DDTHH:MM' for at_iso, or pass in_minutes.")
        if parsed <= dt.datetime.now():
            return ask("That reminder time is already in the past.")
        r = ROUTINES.add_routine(
            name=f"Reminder: {msg[:40]}",
            schedule_kind="once",
            action_kind="say",
            payload=msg,
            at_iso=parsed.isoformat(timespec="minutes"),
            respect_quiet_hours=False,
        )
    else:
        return ask("Tell me when — either how many minutes from now or the exact time.")

    when = dt.datetime.fromtimestamp(r.next_run_ts).strftime("%a %d %b %H:%M")
    return done(f"Reminder set for {when}: '{msg}'.", {"id": r.id, "when": when})


@tool(
    "create_routine",
    "Create a recurring routine (daily, weekly on chosen days, or every N minutes) that either speaks a "
    "message ('say'), runs an assistant instruction ('do', e.g. weather + agenda), or starts a research report ('research').",
    params={
        "name": {"type": "string", "description": "Short title, e.g. 'Weekday Standup Reminder'"},
        "schedule_kind": {"type": "string", "enum": ["daily", "weekly", "interval"]},
        "action_kind": {"type": "string", "enum": ["say", "do", "research"]},
        "payload": {"type": "string", "description": "Text to speak, instruction to execute, or research topic"},
        "time_hhmm": {"type": "string", "description": "24-hour 'HH:MM' for daily/weekly (e.g. '08:30')"},
        "days": {
            "type": "array",
            "items": {"type": "string"},
            "description": f"For weekly: list from {list(WEEKDAYS)}",
        },
        "interval_minutes": {"type": "integer", "description": "For interval: minutes between runs (min 5)"},
    },
    required=("name", "schedule_kind", "action_kind", "payload"),
)
def create_routine(
    name: str,
    schedule_kind: str,
    action_kind: str,
    payload: str,
    time_hhmm: str = "08:30",
    days: list[str] | None = None,
    interval_minutes: int = 60,
):
    try:
        r = ROUTINES.add_routine(
            name=name,
            schedule_kind=schedule_kind,
            action_kind=action_kind,
            payload=payload,
            time_hhmm=time_hhmm,
            days=days,
            interval_minutes=interval_minutes,
        )
    except Exception as e:
        return failed(f"Couldn't create routine: {e}")
    nxt = dt.datetime.fromtimestamp(r.next_run_ts).strftime("%a %d %b %H:%M")
    return done(f"Created routine '{r.name}' (next run: {nxt}).", {"id": r.id, "next_run": nxt})


@tool("list_routines", "List all scheduled reminders, recurring routines, and Quiet Hours settings.")
def list_routines():
    qh, items = ROUTINES.list_all()
    formatted = []
    for r in items:
        nxt = (
            dt.datetime.fromtimestamp(r.next_run_ts).strftime("%Y-%m-%d %H:%M")
            if r.enabled and r.next_run_ts > 0
            else "disabled"
        )
        formatted.append(
            {
                "id": r.id,
                "name": r.name,
                "schedule": r.schedule_kind,
                "action": r.action_kind,
                "enabled": r.enabled,
                "next_run": nxt,
                "payload": r.payload,
            }
        )
    return done(
        f"{len(formatted)} routine(s)/reminder(s) configured.",
        {
            "quiet_hours": {"enabled": qh.enabled, "start": qh.start, "end": qh.end},
            "routines": formatted,
        },
    )


@tool(
    "toggle_routine",
    "Enable or disable a routine by name or ID (e.g. turn 'Morning Briefing' on or off).",
    params={
        "name_or_id": {"type": "string", "description": "Routine name or ID"},
        "enabled": {"type": "boolean", "description": "True to enable, false to pause/disable"},
    },
    required=("name_or_id", "enabled"),
)
def toggle_routine(name_or_id: str, enabled: bool):
    r = ROUTINES.set_enabled(name_or_id, bool(enabled))
    if r is None:
        return ask(f"No routine matched '{name_or_id}'.")
    state = "enabled" if r.enabled else "disabled"
    return done(f"Routine '{r.name}' is now {state}.")


@tool(
    "delete_routine",
    "Delete a reminder or routine by name or ID.",
    params={"name_or_id": {"type": "string"}},
    required=("name_or_id",),
)
def delete_routine(name_or_id: str):
    if ROUTINES.delete(name_or_id):
        return done(f"Deleted routine '{name_or_id}'.")
    return ask(f"No routine matched '{name_or_id}'.")


@tool(
    "set_quiet_hours",
    "Configure Quiet Hours during which unprompted routines stay silent (explicit reminders still ring).",
    params={
        "enabled": {"type": "boolean"},
        "start_hhmm": {"type": "string", "description": "24-hour start time, e.g. '23:00'"},
        "end_hhmm": {"type": "string", "description": "24-hour end time, e.g. '07:00'"},
    },
    required=("enabled",),
)
def set_quiet_hours(enabled: bool, start_hhmm: str = "23:00", end_hhmm: str = "07:00"):
    try:
        qh = ROUTINES.set_quiet_hours(enabled, start_hhmm, end_hhmm)
    except Exception as e:
        return failed(f"Invalid Quiet Hours format: {e}")
    if qh.enabled:
        return done(f"Quiet Hours set to {qh.start}–{qh.end}.")
    return done("Quiet Hours turned off.")
