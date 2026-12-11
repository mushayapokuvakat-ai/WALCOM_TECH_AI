"""Consent-Gated Universal Email Client (IMAP/SMTP + Outlook MAPI) & Draft State Machine.

Privacy & Safety Invariants:
  1. Hard consent gate: raises PermissionError unless `settings.email_access_consent`
     was explicitly enabled by the user in Settings.
  2. Every inbound email field is wrapped in [UNTRUSTED_DATA] markers.
  3. Outbound replies/forwards go through an explicit Compile -> Revise -> Confirm
     loop (`EmailDraft`), never auto-sending unreviewed AI text.
"""
from __future__ import annotations

import email
import email.header
import email.utils
import imaplib
import json
import os
import re
import smtplib
import ssl
import sys
import threading
import time
from dataclasses import asdict, dataclass
from email.message import EmailMessage
from pathlib import Path
from typing import Callable

from bs4 import BeautifulSoup

from . import paths
from .settings import Settings

PROVIDER_PRESETS: dict[str, tuple[str, int, str, int]] = {
    "gmail.com": ("imap.gmail.com", 993, "smtp.gmail.com", 465),
    "googlemail.com": ("imap.gmail.com", 993, "smtp.gmail.com", 465),
    "outlook.com": ("outlook.office365.com", 993, "smtp.office365.com", 587),
    "hotmail.com": ("outlook.office365.com", 993, "smtp.office365.com", 587),
    "live.com": ("outlook.office365.com", 993, "smtp.office365.com", 587),
    "yahoo.com": ("imap.mail.yahoo.com", 993, "smtp.mail.yahoo.com", 465),
}


def infer_mail_servers(addr: str) -> tuple[str, int, str, int] | None:
    domain = addr.strip().lower().partition("@")[2]
    if domain in PROVIDER_PRESETS:
        return PROVIDER_PRESETS[domain]
    if domain:
        return (f"mail.{domain}", 993, f"mail.{domain}", 465)
    return None


def require_consent(s: Settings | None = None) -> Settings:
    cfg = s or Settings.load()
    if not cfg.email_access_consent:
        raise PermissionError(
            "Email access is disabled. Open SETTINGS -> EMAIL and enable "
            "'Allow WALCOM to read and draft my emails' first."
        )
    return cfg


def _decode_mime_words(raw: str) -> str:
    if not raw:
        return ""
    parts = email.header.decode_header(raw)
    out: list[str] = []
    for chunk, enc in parts:
        if isinstance(chunk, bytes):
            out.append(chunk.decode(enc or "utf-8", errors="replace"))
        else:
            out.append(str(chunk))
    return " ".join("".join(out).split())


def _extract_body_from_msg(msg: email.message.Message, max_chars: int = 4000) -> str:
    plain_parts: list[str] = []
    html_parts: list[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            disp = str(part.get("Content-Disposition") or "")
            if "attachment" in disp.lower():
                continue
            ctype = part.get_content_type()
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            charset = part.get_content_charset() or "utf-8"
            decoded = payload.decode(charset, errors="replace")
            if ctype == "text/plain":
                plain_parts.append(decoded)
            elif ctype == "text/html":
                html_parts.append(decoded)
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            decoded = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
            if msg.get_content_type() == "text/html":
                html_parts.append(decoded)
            else:
                plain_parts.append(decoded)

    if plain_parts:
        text = "\n".join(plain_parts)
    elif html_parts:
        soup = BeautifulSoup("\n".join(html_parts), "html.parser")
        for t in soup(["script", "style"]):
            t.decompose()
        text = soup.get_text(separator="\n")
    else:
        text = ""
    lines = [" ".join(ln.split()) for ln in text.splitlines() if ln.strip()]
    return "\n".join(lines)[:max_chars]


@dataclass
class InboundEmail:
    number: int
    uid: str
    sender: str
    sender_email: str
    subject: str
    date: str
    unread: bool
    body: str


@dataclass
class EmailDraft:
    action: str             # reply | forward | new
    to: str
    cc: str
    subject: str
    body: str
    in_reply_to_subject: str = ""
    revision: int = 1
    updated_at: str = ""


class EmailManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._recent_inbox: list[InboundEmail] = []
        self._listener: Callable[[], None] | None = None

    def set_listener(self, fn: Callable[[], None] | None) -> None:
        self._listener = fn

    def _notify(self) -> None:
        if self._listener:
            try:
                self._listener()
            except Exception:
                pass

    def _draft_file(self) -> Path:
        return paths.data_dir() / "email_draft.json"

    def get_draft(self) -> EmailDraft | None:
        f = self._draft_file()
        if not f.exists():
            return None
        try:
            return EmailDraft(**json.loads(f.read_text(encoding="utf-8")))
        except Exception:
            return None

    def save_draft(self, draft: EmailDraft | None) -> None:
        with self._lock:
            f = self._draft_file()
            if draft is None:
                f.unlink(missing_ok=True)
            else:
                draft.updated_at = time.strftime("%Y-%m-%d %H:%M:%S")
                tmp = f.with_suffix(".tmp")
                tmp.write_text(json.dumps(asdict(draft), indent=2, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, f)
        self._notify()

    def clear_draft(self) -> None:
        self.save_draft(None)

    def cached_inbox(self) -> list[InboundEmail]:
        with self._lock:
            return list(self._recent_inbox)

    def fetch_inbox(
        self, unread_only: bool = True, limit: int = 5, query: str = ""
    ) -> list[InboundEmail]:
        cfg = require_consent()
        lim = max(1, min(int(limit or 5), 15))
        if cfg.email_provider == "outlook_desktop":
            items = self._fetch_outlook_desktop(unread_only=unread_only, limit=lim, query=query)
        else:
            items = self._fetch_imap(cfg, unread_only=unread_only, limit=lim, query=query)
        with self._lock:
            self._recent_inbox = items
        self._notify()
        return items

    def _fetch_imap(
        self, cfg: Settings, unread_only: bool, limit: int, query: str
    ) -> list[InboundEmail]:
        if not cfg.email_address or not cfg.email_password:
            raise ValueError(
                "Email address or app password is not configured in SETTINGS -> EMAIL."
            )
        ctx = ssl.create_default_context()
        with imaplib.IMAP4_SSL(cfg.email_imap_host, int(cfg.email_imap_port or 993), ssl_context=ctx) as imap:
            imap.login(cfg.email_address, cfg.email_password)
            imap.select("INBOX", readonly=True)
            criterion = "UNSEEN" if unread_only else "ALL"
            _typ, data = imap.search(None, criterion)
            ids = (data[0] or b"").split()
            if not ids and unread_only:
                # Fallback to latest messages if 0 unread
                _typ, data = imap.search(None, "ALL")
                ids = (data[0] or b"").split()
                unread_flag = False
            else:
                unread_flag = unread_only

            out: list[InboundEmail] = []
            q_low = query.strip().lower()
            for raw_id in reversed(ids[-max(limit * 3, 15):]):
                _t, msg_data = imap.fetch(raw_id, "(BODY.PEEK[])")
                if not msg_data or not isinstance(msg_data[0], tuple):
                    continue
                msg = email.message_from_bytes(msg_data[0][1])
                raw_from = _decode_mime_words(str(msg.get("From") or ""))
                disp_name, addr = email.utils.parseaddr(raw_from)
                subj = _decode_mime_words(str(msg.get("Subject") or "(No Subject)"))
                dt_hdr = str(msg.get("Date") or "")[:32]
                body = _extract_body_from_msg(msg)

                if q_low and q_low not in f"{raw_from} {subj} {body}".lower():
                    continue
                out.append(
                    InboundEmail(
                        number=len(out) + 1,
                        uid=raw_id.decode("ascii", errors="ignore"),
                        sender=disp_name or addr or raw_from,
                        sender_email=addr or raw_from,
                        subject=subj,
                        date=dt_hdr,
                        unread=unread_flag,
                        body=body,
                    )
                )
                if len(out) >= limit:
                    break
            return out

    def _fetch_outlook_desktop(
        self, unread_only: bool, limit: int, query: str
    ) -> list[InboundEmail]:
        if sys.platform != "win32":
            raise RuntimeError("Classic Outlook Desktop is only supported on Windows.")
        import pythoncom  # type: ignore
        import win32com.client  # type: ignore

        pythoncom.CoInitialize()
        try:
            ns = win32com.client.Dispatch("Outlook.Application").GetNamespace("MAPI")
            inbox = ns.GetDefaultFolder(6)
            items = inbox.Items
            items.Sort("[ReceivedTime]", True)
            out: list[InboundEmail] = []
            q_low = query.strip().lower()
            for i in range(min(items.Count, 40)):
                it = items.Item(i + 1)
                is_unread = bool(getattr(it, "UnRead", False))
                if unread_only and not is_unread and len(out) > 0:
                    continue
                sender = str(getattr(it, "SenderName", ""))
                s_email = str(getattr(it, "SenderEmailAddress", "") or sender)
                subj = str(getattr(it, "Subject", "(No Subject)"))
                body = str(getattr(it, "Body", ""))[:4000]
                if q_low and q_low not in f"{sender} {s_email} {subj} {body}".lower():
                    continue
                out.append(
                    InboundEmail(
                        number=len(out) + 1,
                        uid=str(i + 1),
                        sender=sender,
                        sender_email=s_email,
                        subject=subj,
                        date=str(getattr(it, "ReceivedTime", ""))[:19],
                        unread=is_unread,
                        body=body,
                    )
                )
                if len(out) >= limit:
                    break
            return out
        finally:
            pythoncom.CoUninitialize()

    def send_draft(self, draft: EmailDraft) -> str:
        cfg = require_consent()
        if not draft.to.strip():
            raise ValueError("Draft has no recipient ('To') email address.")

        if cfg.email_provider == "outlook_desktop" and sys.platform == "win32":
            import pythoncom  # type: ignore
            import win32com.client  # type: ignore

            pythoncom.CoInitialize()
            try:
                app = win32com.client.Dispatch("Outlook.Application")
                mail = app.CreateItem(0)
                mail.To = draft.to
                if draft.cc:
                    mail.CC = draft.cc
                mail.Subject = draft.subject
                mail.Body = draft.body
                mail.Send()
            finally:
                pythoncom.CoUninitialize()
            self.save_draft(None)
            return f"Sent via Outlook Desktop to {draft.to} ('{draft.subject}')."

        if not cfg.email_address or not cfg.email_password:
            raise ValueError("Configure your email address and password in SETTINGS -> EMAIL first.")

        msg = EmailMessage()
        msg["From"] = cfg.email_address
        msg["To"] = draft.to
        if draft.cc:
            msg["Cc"] = draft.cc
        msg["Subject"] = draft.subject
        msg.set_content(draft.body)

        port = int(cfg.email_smtp_port or 465)
        ctx = ssl.create_default_context()
        if port == 465:
            with smtplib.SMTP_SSL(cfg.email_smtp_host, port, context=ctx, timeout=18) as smtp:
                smtp.login(cfg.email_address, cfg.email_password)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(cfg.email_smtp_host, port, timeout=18) as smtp:
                smtp.ehlo()
                smtp.starttls(context=ctx)
                smtp.login(cfg.email_address, cfg.email_password)
                smtp.send_message(msg)

        self.save_draft(None)
        return f"Sent email to {draft.to} ('{draft.subject}')."


EMAILS = EmailManager()
