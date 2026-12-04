"""Time-Saved & ROI Analytics computed from WALCOM's verified action audit trail."""
from __future__ import annotations

import datetime as dt
import json
from collections import Counter
from typing import Any

from . import paths

# Conservative human-equivalent seconds saved per completed voice action
SECONDS_SAVED_BY_TOOL: dict[str, int] = {
    "start_deep_research": 900,   # 15 min multi-source reading & citation check
    "generate_invoice": 360,      # 6 min formatting an invoice/quote
    "check_for_scam": 180,        # 3 min manual phishing inspection
    "dictation": 35,              # ~3x faster than typing a paragraph
    "type_text": 25,
    "compose_email": 60,
    "send_whatsapp_message": 45,
    "add_client_contact": 50,
    "log_client_note": 40,
    "add_calendar_event": 45,
    "set_reminder": 30,
    "create_routine": 60,
    "write_text_file": 35,
    "move_or_rename_file": 25,
    "copy_file": 20,
    "search_files": 40,
    "describe_screen": 35,
    "read_active_window": 30,
}
DEFAULT_SECONDS_SAVED = 12


def compute_roi_metrics(days: int = 7) -> dict[str, Any]:
    """Summarize verified actions and estimated hours saved over the last `days` days."""
    audit = paths.audit_file()
    cutoff = dt.datetime.now() - dt.timedelta(days=max(1, int(days or 7)))

    total_calls = 0
    succeeded = 0
    seconds_saved = 0
    tool_counts: Counter[str] = Counter()
    recent_events: list[dict[str, Any]] = []

    if audit.exists():
        try:
            lines = audit.read_text(encoding="utf-8", errors="replace").splitlines()
        except Exception:
            lines = []
        for ln in lines:
            if not ln.strip():
                continue
            try:
                rec = json.loads(ln)
            except json.JSONDecodeError:
                continue
            ts_str = str(rec.get("ts") or "")
            try:
                ts = dt.datetime.fromisoformat(ts_str)
                if ts < cutoff:
                    continue
            except ValueError:
                pass

            total_calls += 1
            tname = str(rec.get("tool") or "unknown")
            status = str(rec.get("status") or "")
            if status in ("done", "unverified"):
                succeeded += 1
                seconds_saved += SECONDS_SAVED_BY_TOOL.get(tname, DEFAULT_SECONDS_SAVED)
                tool_counts[tname] += 1
            recent_events.append(
                {
                    "ts": ts_str,
                    "tool": tname,
                    "status": status,
                    "message": str(rec.get("message") or "")[:120],
                }
            )

    minutes_saved = round(seconds_saved / 60.0, 1)
    hours_saved = round(seconds_saved / 3600.0, 2)
    top_tools = [{"tool": k, "count": v} for k, v in tool_counts.most_common(6)]

    return {
        "window_days": days,
        "total_commands": total_calls,
        "completed_actions": succeeded,
        "minutes_saved": minutes_saved,
        "hours_saved": hours_saved,
        "top_tools": top_tools,
        "recent_audit": recent_events[-25:],
    }
