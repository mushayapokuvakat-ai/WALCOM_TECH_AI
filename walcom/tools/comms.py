"""Calendar / Agenda, Email, and WhatsApp messaging tools for WALCOM.

  * Agenda events are stored locally (encrypted with Windows DPAPI) so offline
    scheduling & Morning Briefings always work, with optional 1-step export to
    Google Calendar web or .ics / Outlook.
  * Outbound messages (send_whatsapp_message, send_outlook_email) are Risk.SENSITIVE
    so WALCOM ALWAYS confirms the recipient and text with the user before sending.
  * Inbound emails/appointments are wrapped in [UNTRUSTED_DATA] markers.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import sqlite3
import sys
import threading
import time
import urllib.parse
import webbrowser

from .. import paths, secrets
from ..memory import MEMORY
from . import uia, winapi
from .base import Risk, ask, done, failed, tool, unverified
from .files import wrap_untrusted

_AGENDA_LOCK = threading.RLock()


def _agenda_db():
    return paths.data_dir() / "agenda.sqlite3"


def _connect_agenda() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_agenda_db()), timeout=10.0)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            start_iso TEXT NOT NULL,
            end_iso TEXT NOT NULL,
            cipher_payload TEXT NOT NULL
        )
        """
    )
    return conn


# ═══════════════════════════════════════════════════ Calendar & Agenda ════
@tool(
    "add_calendar_event",
    "Add an appointment or event to the user's calendar/agenda. Also optionally opens a pre-filled "
    "Google Calendar tab ('google_web') or .ics invite ('ics') for external sync.",
    params={
        "title": {"type": "string", "description": "Event title"},
        "start_iso": {"type": "string", "description": "Local start 'YYYY-MM-DDTHH:MM'"},
        "duration_minutes": {"type": "integer", "description": "Duration in minutes (default 60)"},
        "location": {"type": "string", "description": "Optional location or meeting link"},
        "notes": {"type": "string", "description": "Optional notes"},
        "sync_to": {
            "type": "string",
            "enum": ["local_only", "google_web", "ics"],
            "description": "Default local_only",
        },
    },
    required=("title", "start_iso"),
)
def add_calendar_event(
    title: str,
    start_iso: str,
    duration_minutes: int = 60,
    location: str = "",
    notes: str = "",
    sync_to: str = "local_only",
):
    clean_title = title.strip()
    if not clean_title:
        return ask("What is the title of the calendar event?")
    try:
        start_dt = dt.datetime.fromisoformat(start_iso.strip())
    except ValueError:
        return ask("Provide start_iso as 'YYYY-MM-DDTHH:MM', e.g. '2026-12-05T14:30'.")

    dur = max(5, min(int(duration_minutes or 60), 1440))
    end_dt = start_dt + dt.timedelta(minutes=dur)
    import json

    blob = secrets.protect(
        json.dumps({"title": clean_title, "location": location.strip(), "notes": notes.strip()})
    )
    with _AGENDA_LOCK, _connect_agenda() as conn:
        cur = conn.execute(
            "INSERT INTO events (start_iso, end_iso, cipher_payload) VALUES (?, ?, ?)",
            (start_dt.isoformat(timespec="minutes"), end_dt.isoformat(timespec="minutes"), blob),
        )
        ev_id = int(cur.lastrowid or 0)

    sync = (sync_to or "local_only").lower()
    if sync == "google_web":
        fmt = "%Y%m%dT%H%M00"
        q = urllib.parse.urlencode(
            {
                "action": "TEMPLATE",
                "text": clean_title,
                "dates": f"{start_dt.strftime(fmt)}/{end_dt.strftime(fmt)}",
                "location": location,
                "details": notes,
            }
        )
        webbrowser.open(f"https://calendar.google.com/calendar/render?{q}", new=2)
    elif sync == "ics" and sys.platform == "win32":
        ics_path = paths.data_dir() / f"event_{ev_id}.ics"
        fmt = "%Y%m%dT%H%M00"
        ics_body = (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//WALCOM//EN\r\nBEGIN:VEVENT\r\n"
            f"DTSTART:{start_dt.strftime(fmt)}\r\nDTEND:{end_dt.strftime(fmt)}\r\n"
            f"SUMMARY:{clean_title}\r\nLOCATION:{location}\r\nDESCRIPTION:{notes}\r\n"
            "END:VEVENT\r\nEND:VCALENDAR\r\n"
        )
        ics_path.write_text(ics_body, encoding="utf-8")
        try:
            os.startfile(str(ics_path))  # noqa: S606
        except OSError:
            pass

    pretty = start_dt.strftime("%a %d %b %Y %H:%M")
    return done(f"Scheduled '{clean_title}' for {pretty} ({dur} min).", {"id": ev_id, "start": pretty})


@tool(
    "list_upcoming_events",
    "List upcoming calendar/agenda events for the next N days (default 7).",
    params={"days_ahead": {"type": "integer", "description": "Default 7"}},
)
def list_upcoming_events(days_ahead: int = 7):
    import json

    now = dt.datetime.now()
    horizon = now + dt.timedelta(days=max(1, min(int(days_ahead or 7), 90)))
    now_s = (now - dt.timedelta(hours=2)).isoformat(timespec="minutes")
    hor_s = horizon.isoformat(timespec="minutes")

    with _AGENDA_LOCK, _connect_agenda() as conn:
        rows = conn.execute(
            "SELECT id, start_iso, end_iso, cipher_payload FROM events "
            "WHERE end_iso >= ? AND start_iso <= ? ORDER BY start_iso ASC",
            (now_s, hor_s),
        ).fetchall()

    events = []
    for ev_id, s_iso, e_iso, cipher in rows:
        raw = secrets.unprotect(cipher)
        if not raw:
            continue
        meta = json.loads(raw)
        events.append(
            {
                "id": int(ev_id),
                "title": meta.get("title", ""),
                "start": s_iso,
                "end": e_iso,
                "location": meta.get("location", ""),
            }
        )
    return done(f"{len(events)} upcoming event(s) in the next {days_ahead} day(s).", {"events": events})


@tool(
    "delete_calendar_event",
    "Remove a calendar event from WALCOM's agenda by ID or title.",
    params={"id_or_title": {"type": "string"}},
    required=("id_or_title",),
)
def delete_calendar_event(id_or_title: str):
    import json

    q = id_or_title.strip()
    if not q:
        return ask("Which event should I delete?")
    with _AGENDA_LOCK, _connect_agenda() as conn:
        if q.isdigit():
            cur = conn.execute("DELETE FROM events WHERE id = ?", (int(q),))
            if (cur.rowcount or 0) > 0:
                return done(f"Deleted event #{q}.")
        rows = conn.execute("SELECT id, cipher_payload FROM events").fetchall()
        for ev_id, cipher in rows:
            plain = secrets.unprotect(cipher)
            if plain and q.lower() in json.loads(plain).get("title", "").lower():
                conn.execute("DELETE FROM events WHERE id = ?", (int(ev_id),))
                return done(f"Deleted calendar event matching '{q}'.")
    return ask(f"No calendar event matched '{q}'.")


# ═══════════════════════════════════════════════════ Email ════════════════
@tool(
    "compose_email",
    "Open a pre-filled email draft in the user's email app ('default'), Gmail ('gmail'), or Outlook Web ('outlook_web') "
    "so the user can review it or ask you to click Send.",
    params={
        "to": {"type": "string", "description": "Recipient email address (optional if drafting)"},
        "subject": {"type": "string", "description": "Email subject line"},
        "body": {"type": "string", "description": "Email body text"},
        "provider": {
            "type": "string",
            "enum": ["default", "gmail", "outlook_web"],
            "description": "Default 'default' (opens mailto: / Gmail)",
        },
    },
    required=("subject", "body"),
)
def compose_email(subject: str, body: str, to: str = "", provider: str = "default"):
    prov = (provider or "default").lower()
    if prov == "gmail":
        params = urllib.parse.urlencode({"view": "cm", "fs": "1", "to": to, "su": subject, "body": body})
        webbrowser.open(f"https://mail.google.com/mail/?{params}", new=2)
        return unverified(f"Opened Gmail compose draft ('{subject}').")
    if prov == "outlook_web":
        params = urllib.parse.urlencode({"to": to, "subject": subject, "body": body})
        webbrowser.open(f"https://outlook.live.com/mail/0/deeplink/compose?{params}", new=2)
        return unverified(f"Opened Outlook Web compose draft ('{subject}').")

    q = urllib.parse.urlencode({"subject": subject, "body": body}, quote_via=urllib.parse.quote)
    webbrowser.open(f"mailto:{urllib.parse.quote(to)}?{q}")
    return unverified(f"Opened email draft to '{to or '(unspecified)'}' with subject '{subject}'.")


@tool(
    "read_outlook_inbox",
    "Read the latest messages from Microsoft Outlook Desktop (if classic Outlook is configured on this PC).",
    params={"count": {"type": "integer", "description": "Number of recent emails to read (1–15, default 5)"}},
)
def read_outlook_inbox(count: int = 5):
    if sys.platform != "win32":
        return failed("Outlook COM is only available on Windows.")
    n = max(1, min(int(count or 5), 15))
    try:
        import pythoncom  # type: ignore
        import win32com.client  # type: ignore

        pythoncom.CoInitialize()
        try:
            outlook = win32com.client.Dispatch("Outlook.Application").GetNamespace("MAPI")
            inbox = outlook.GetDefaultFolder(6)  # olFolderInbox = 6
            items = inbox.Items
            items.Sort("[ReceivedTime]", True)
            msgs = []
            for i in range(min(n, items.Count)):
                it = items.Item(i + 1)
                msgs.append(
                    {
                        "from": str(getattr(it, "SenderName", "")),
                        "subject": wrap_untrusted(str(getattr(it, "Subject", "")), "email_subject"),
                        "received": str(getattr(it, "ReceivedTime", ""))[:19],
                        "unread": bool(getattr(it, "UnRead", False)),
                        "preview": wrap_untrusted(str(getattr(it, "Body", ""))[:500], "email_body"),
                    }
                )
            return done(f"Read {len(msgs)} recent Outlook email(s).", {"emails": msgs})
        finally:
            pythoncom.CoUninitialize()
    except Exception:
        return failed(
            "Classic Outlook Desktop MAPI isn't configured on this PC. Ask me to open Gmail or Outlook Web instead."
        )


# ═══════════════════════════════════════════════════ WhatsApp ═════════════
def _resolve_phone_from_memory(contact_or_phone: str) -> str:
    raw = contact_or_phone.strip()
    digits = re.sub(r"[^\d+]", "", raw)
    if len(re.sub(r"\D", "", digits)) >= 8:
        return digits.lstrip("+")

    # Look up contact phone number in encrypted memory (e.g. "Mom's phone is +27821234567")
    hits = MEMORY.search(raw, limit=5)
    for h in hits:
        m = re.search(r"\+?\d[\d\s\-]{7,16}\d", h.fact)
        if m:
            return re.sub(r"\D", "", m.group(0))
    return ""


@tool(
    "open_whatsapp_chat",
    "Open WhatsApp (Desktop or Web) to a phone number or remembered contact, optionally pre-filling a message draft.",
    params={
        "contact_or_phone": {
            "type": "string",
            "description": "Phone number with country code (e.g. '+2782...') or a contact name saved in memory",
        },
        "draft_text": {"type": "string", "description": "Optional message text to pre-fill without sending"},
    },
    required=("contact_or_phone",),
)
def open_whatsapp_chat(contact_or_phone: str, draft_text: str = ""):
    phone = _resolve_phone_from_memory(contact_or_phone)
    if not phone:
        return ask(
            f"I don't have a phone number with country code for '{contact_or_phone}' yet. "
            "Tell me their number (e.g. +27...) and I can remember it too."
        )
    q = f"phone={phone}"
    if draft_text.strip():
        q += "&text=" + urllib.parse.quote(draft_text.strip())
    try:
        os.startfile(f"whatsapp://send?{q}")  # noqa: S606
        return unverified(f"Opened WhatsApp chat for +{phone}.")
    except OSError:
        webbrowser.open(f"https://web.whatsapp.com/send?{q}", new=2)
        return unverified(f"Opened WhatsApp Web for +{phone}.")


@tool(
    "send_whatsapp_message",
    "Send a WhatsApp message to a phone number or remembered contact (confirms recipient & message with the user first).",
    params={
        "contact_or_phone": {"type": "string", "description": "Phone number with country code or remembered contact"},
        "message": {"type": "string", "description": "Exact message text to send"},
    },
    required=("contact_or_phone", "message"),
    risk=Risk.SENSITIVE,
    confirm=lambda a: f"Send WhatsApp to {a.get('contact_or_phone', '')}: \"{str(a.get('message', ''))[:90]}\"?",
)
def send_whatsapp_message(contact_or_phone: str, message: str):
    text = message.strip()
    if not text:
        return ask("What message should I send?")
    phone = _resolve_phone_from_memory(contact_or_phone)
    if not phone:
        return ask(
            f"I need a phone number (with country code) for '{contact_or_phone}' before I can message them."
        )

    q = f"phone={phone}&text={urllib.parse.quote(text)}"
    try:
        os.startfile(f"whatsapp://send?{q}")  # noqa: S606
    except OSError:
        webbrowser.open(f"https://web.whatsapp.com/send?{q}", new=2)
        return unverified(
            f"Opened WhatsApp Web with your message to +{phone} pre-filled; confirm in the browser tab to send."
        )

    # Wait for WhatsApp Desktop window to focus, then click its 'Send' button via UI Automation
    wa_win = None
    for _ in range(20):
        time.sleep(0.25)
        wins = winapi.find_windows("whatsapp")
        if wins:
            wa_win = wins[0]
            break
    if wa_win is None:
        return unverified(f"Opened WhatsApp link for +{phone}, but couldn't find the WhatsApp Desktop window.")

    winapi.bring_to_front(wa_win.hwnd)
    time.sleep(0.6)
    try:
        elems = uia.scan_window_elements(wa_win.hwnd)
        send_btns = uia.match_elements(elems, "send", control_type="button")
        if send_btns:
            cx, cy = send_btns[0].center
            winapi.mouse_click("left", cx, cy)
            return done(f"Clicked Send on WhatsApp message to +{phone}.")
    except Exception:
        pass

    return unverified(
        f"Pre-filled your message to +{phone} in WhatsApp Desktop — say 'press enter' or click Send after checking the chat."
    )
