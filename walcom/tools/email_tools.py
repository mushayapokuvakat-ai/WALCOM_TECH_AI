"""Voice & remote tools for Opt-In Email Reading, AI Reply/Forward Compilation, Revision & Confirmed Sending."""
from __future__ import annotations

from ..email_client import EMAILS, EmailDraft, InboundEmail
from ..settings import Settings
from .base import Risk, ask, done, failed, tool
from .files import wrap_untrusted


def _find_cached_email(email_number: int) -> InboundEmail | None:
    items = EMAILS.cached_inbox()
    for it in items:
        if it.number == int(email_number):
            return it
    return None


@tool(
    "read_user_emails",
    "Read the user's unread or latest emails ONLY when the user has enabled Email Access Consent in Settings. "
    "After reading, you can offer to compile a reply or forward.",
    params={
        "unread_only": {"type": "boolean", "description": "Default true"},
        "limit": {"type": "integer", "description": "Number of emails to fetch (1–10, default 5)"},
        "query": {"type": "string", "description": "Optional filter by sender or subject keyword"},
    },
)
def read_user_emails(unread_only: bool = True, limit: int = 5, query: str = ""):
    try:
        items = EMAILS.fetch_inbox(unread_only=bool(unread_only), limit=int(limit or 5), query=query)
    except PermissionError as e:
        return ask(str(e))
    except Exception as e:
        return failed(f"Couldn't read emails: {e}")

    serialized = [
        {
            "number": it.number,
            "from": f"{it.sender} <{it.sender_email}>",
            "subject": wrap_untrusted(it.subject, "email_subject"),
            "date": it.date,
            "unread": it.unread,
            "body": wrap_untrusted(it.body[:1800], "email_body"),
        }
        for it in items
    ]
    return done(
        f"Fetched {len(items)} email(s).",
        {"emails": serialized},
    )


@tool(
    "compile_email_response",
    "Compile a draft email reply, forward, or new email and stage it for the user to review and edit. "
    "NEVER sends immediately — always read/summarize the compiled draft to the user and ask if they want changes.",
    params={
        "action": {"type": "string", "enum": ["reply", "forward", "new"]},
        "body": {"type": "string", "description": "The full compiled email text ready for user review"},
        "email_number": {
            "type": "integer",
            "description": "1-based email number from read_user_emails (for reply or forward)",
        },
        "to_address": {
            "type": "string",
            "description": "Recipient email (required for 'forward' and 'new'; auto-filled from sender for 'reply')",
        },
        "subject": {"type": "string", "description": "Subject (auto-filled Re:/Fwd: for reply/forward if omitted)"},
        "cc": {"type": "string", "description": "Optional CC email address(es)"},
    },
    required=("action", "body"),
)
def compile_email_response(
    action: str,
    body: str,
    email_number: int = 1,
    to_address: str = "",
    subject: str = "",
    cc: str = "",
):
    if not Settings.load().email_access_consent:
        return ask(
            "Email access is turned OFF in Settings. Enable 'Allow WALCOM to read and draft my emails' first."
        )

    act = action.strip().lower()
    src = _find_cached_email(email_number) if act in ("reply", "forward") else None
    to_val = to_address.strip()
    subj_val = subject.strip()
    draft_body = body.strip()

    if act == "reply":
        if src is None and not to_val:
            return ask("Call read_user_emails first or specify which email address to reply to.")
        if src is not None:
            to_val = to_val or src.sender_email
            if not subj_val:
                subj_val = src.subject if src.subject.lower().startswith("re:") else f"Re: {src.subject}"
    elif act == "forward":
        if not to_val:
            return ask("Who should I forward this email to? Provide their email address.")
        if src is not None:
            if not subj_val:
                subj_val = src.subject if src.subject.lower().startswith("fwd:") else f"Fwd: {src.subject}"
            draft_body = (
                f"{draft_body}\n\n"
                f"---------- Forwarded message ----------\n"
                f"From: {src.sender} <{src.sender_email}>\n"
                f"Date: {src.date}\n"
                f"Subject: {src.subject}\n\n"
                f"{src.body[:2500]}"
            )
    else:
        if not to_val:
            return ask("What is the recipient's email address?")
        subj_val = subj_val or "Message from WALCOM"

    draft = EmailDraft(
        action=act,
        to=to_val,
        cc=cc.strip(),
        subject=subj_val,
        body=draft_body,
        in_reply_to_subject=src.subject if src else "",
        revision=1,
    )
    EMAILS.save_draft(draft)
    return done(
        f"Compiled {act} draft to {draft.to} ('{draft.subject}'). Read it to the user and ask if they want any changes before sending.",
        {
            "to": draft.to,
            "cc": draft.cc,
            "subject": draft.subject,
            "body": draft.body,
            "revision": draft.revision,
        },
    )


@tool(
    "edit_compiled_email_draft",
    "Update the pending email draft after the user asks for changes (e.g. tone, extra details, CC, recipient). "
    "After updating, read back the revised draft and ask if they are ready to send.",
    params={
        "updated_body": {"type": "string", "description": "Full revised email body"},
        "updated_to": {"type": "string", "description": "Optional updated To address"},
        "updated_cc": {"type": "string", "description": "Optional updated CC address"},
        "updated_subject": {"type": "string", "description": "Optional updated Subject"},
    },
    required=("updated_body",),
)
def edit_compiled_email_draft(
    updated_body: str,
    updated_to: str = "",
    updated_cc: str = "",
    updated_subject: str = "",
):
    draft = EMAILS.get_draft()
    if draft is None:
        return ask("There is no compiled email draft waiting right now — call compile_email_response first.")
    draft.body = updated_body.strip()
    if updated_to.strip():
        draft.to = updated_to.strip()
    if updated_cc.strip():
        draft.cc = updated_cc.strip()
    if updated_subject.strip():
        draft.subject = updated_subject.strip()
    draft.revision += 1
    EMAILS.save_draft(draft)
    return done(
        f"Updated email draft (revision #{draft.revision}) to {draft.to}. Ask the user to confirm if they're ready to send.",
        {
            "to": draft.to,
            "cc": draft.cc,
            "subject": draft.subject,
            "body": draft.body,
            "revision": draft.revision,
        },
    )


@tool(
    "send_compiled_email_draft",
    "Send the currently staged email draft ONLY after the user has reviewed it and agreed to send.",
    risk=Risk.SENSITIVE,
    confirm=lambda _a: (
        f"Send email to {EMAILS.get_draft().to} — '{EMAILS.get_draft().subject}'?"
        if EMAILS.get_draft()
        else "Send the compiled email draft now?"
    ),
)
def send_compiled_email_draft():
    draft = EMAILS.get_draft()
    if draft is None:
        return ask("There is no pending email draft to send.")
    try:
        msg = EMAILS.send_draft(draft)
    except PermissionError as e:
        return ask(str(e))
    except Exception as e:
        return failed(f"Couldn't send email: {e}")
    return done(msg)
