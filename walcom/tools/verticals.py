"""Phase 6 Vertical Pack Tools: Accessibility, Elder-Care (Scam Guardian + Wellness),
Small Business (DPAPI-Encrypted CRM + Voice Invoice Generator + ROI Summary), & Language/Pack Switching."""
from __future__ import annotations

import datetime as dt
import html
import ipaddress
import json
import re
import sqlite3
import threading
import time
import urllib.parse
import uuid
from typing import Any, Callable

from .. import paths, secrets
from ..analytics import compute_roi_metrics
from ..packs import LANGUAGE_NAMES, PACKS
from ..settings import Settings
from ..undo import LEDGER
from . import uia, winapi
from .base import ask, done, failed, tool
from .files import resolve_path, wrap_untrusted

_PACK_LISTENER: Callable[[str], None] | None = None


def set_pack_listener(fn: Callable[[str], None] | None) -> None:
    global _PACK_LISTENER
    _PACK_LISTENER = fn


# ═══════════════════════════════════════════ 1. Accessibility Pack Tools ══
@tool(
    "read_active_window",
    "Read the active window's title, visible text labels, and clickable buttons aloud in clean screen-reader "
    "order (works 100% offline via Windows UI Automation — ideal for blind and low-vision users).",
    params={"app": {"type": "string", "description": "Optional app name; empty = active window"}},
)
def read_active_window(app: str = ""):
    w = winapi.find_windows(app)[0] if app.strip() and winapi.find_windows(app) else winapi.target_window()
    if w is None:
        return ask("There is no active window to read right now.")

    texts: list[str] = []
    controls: list[str] = []
    try:
        uia_obj, _mod = uia._get_uia()
        root = uia_obj.ElementFromHandle(w.hwnd)
        walker = uia_obj.ControlViewWalker
        queue = [root]
        visited = 0
        while queue and visited < 500:
            cur = queue.pop(0)
            visited += 1
            try:
                if not cur.CurrentIsOffscreen:
                    ctype = int(cur.CurrentControlType)
                    nm = " ".join((cur.CurrentName or "").split())
                    if ctype == 50020 and nm and len(texts) < 25:  # UIA_TextControlTypeId
                        if nm not in texts:
                            texts.append(nm[:160])
                    elif ctype in uia.CONTROL_TYPES and nm and len(controls) < 25:
                        entry = f"{uia.CONTROL_TYPES[ctype]}: {nm[:80]}"
                        if entry not in controls:
                            controls.append(entry)
            except Exception:
                pass
            try:
                ch = walker.GetFirstChildElement(cur)
                while ch is not None:
                    queue.append(ch)
                    ch = walker.GetNextSiblingElement(ch)
            except Exception:
                pass
    except Exception as e:
        return failed(f"Couldn't read '{w.title}' via UI Automation: {e}")

    summary = f"Window '{w.title}' ({w.exe}): {len(texts)} text block(s), {len(controls)} interactive control(s)."
    return done(
        summary,
        {
            "window": w.title,
            "visible_text": wrap_untrusted("\n".join(texts), f"window:{w.title}"),
            "controls": controls,
        },
    )


@tool(
    "set_speech_speed",
    "Adjust local spoken voice speed from -3 (extra slow & clear) to +4 (fast screen-reader pace); 0 is normal.",
    params={"rate": {"type": "integer", "description": "Speed from -3 to 4"}},
    required=("rate",),
)
def set_speech_speed(rate: int):
    r = max(-3, min(int(rate), 4))
    s = Settings.load()
    s.speech_rate = r
    s.save()
    return done(f"Set speech speed to {r:+d}.")


# ═══════════════════════════════════════════ 2. Elder-Care & Scam Guardian ═
_SCAM_SIGNALS: list[tuple[re.Pattern[str], int, str]] = [
    (
        re.compile(r"\b(otp|one[\-\s]?time\s*pin|verification\s*code|cvv|pin\s*number|seed\s*phrase)\b", re.I),
        45,
        "Asks for a secret code, PIN, CVV, or OTP (legitimate banks/services never ask you to read or send these).",
    ),
    (
        re.compile(r"\b(gift\s*card|itunes\s*card|steam\s*card|bitcoin|usdt|crypto\s*wallet|wire\s*transfer|western\s*union)\b", re.I),
        50,
        "Demands payment by gift card, cryptocurrency, or wire transfer — a classic scam payment method.",
    ),
    (
        re.compile(r"\b(account\s*(?:suspended|locked|blocked)|urgent\s*action|within\s*24\s*hours|warrant|arrest|tax\s*refund\s*pending|sars\s*refund)\b", re.I),
        35,
        "Uses high-pressure urgency, account-suspension threats, or fake refund lures.",
    ),
    (
        re.compile(r"\b(won\s*a\s*prize|lottery\s*winner|unclaimed\s*inheritance|claim\s*your\s*reward)\b", re.I),
        45,
        "Promises an unexpected prize, lottery win, or inheritance.",
    ),
    (
        re.compile(r"\b(anydesk|teamviewer|ultraviewer|quick\s*assist)\b", re.I),
        40,
        "Asks you to install remote-control software (scammers use this to drain bank accounts).",
    ),
]


def analyze_scam_signals(content: str) -> tuple[str, int, list[str]]:
    """Deterministic scam & phishing analyzer returning (verdict, score_0_100, reasons)."""
    reasons: list[str] = []
    score = 0
    for pat, pts, explanation in _SCAM_SIGNALS:
        if pat.search(content):
            score += pts
            reasons.append(explanation)

    for m in re.finditer(r"https?://[^\s<>\"')]+", content, flags=re.I):
        url = m.group(0)
        parsed = urllib.parse.urlparse(url)
        host = (parsed.hostname or "").lower()
        if "@" in parsed.netloc:
            score += 45
            reasons.append(f"Link '{url[:60]}' hides its real destination behind an '@' sign.")
        if "xn--" in host:
            score += 40
            reasons.append(f"Link domain '{host}' uses look-alike punycode characters.")
        try:
            ipaddress.ip_address(host)
            score += 35
            reasons.append(f"Link points to a raw IP address ({host}) instead of a real company domain.")
        except ValueError:
            pass
        if parsed.path.lower().endswith((".exe", ".scr", ".bat", ".vbs", ".apk", ".msi")):
            score += 45
            reasons.append(f"Link tries to download an executable program ({parsed.path[-12:]}).")

    score = min(100, score)
    if score >= 60:
        verdict = "HIGH_SCAM_RISK"
    elif score >= 30:
        verdict = "SUSPICIOUS"
    else:
        verdict = "NO_OBVIOUS_RED_FLAGS"
    return verdict, score, reasons


@tool(
    "check_for_scam",
    "Check a suspicious SMS, WhatsApp message, email, pop-up, or web link for phishing and scam red flags. "
    "If text_or_url is omitted, checks whatever text is copied on the clipboard.",
    params={"text_or_url": {"type": "string", "description": "Message text or URL to inspect"}},
)
def check_for_scam(text_or_url: str = ""):
    sample = text_or_url.strip()
    if not sample:
        from .os_settings import read_clipboard

        clip = read_clipboard()
        sample = str((clip.data or {}).get("clipboard") or "").strip()
    if not sample:
        return ask("Paste or tell me the message or link you want me to check for scams.")

    verdict, score, reasons = analyze_scam_signals(sample)
    if verdict == "HIGH_SCAM_RISK":
        advice = "DANGER — Do NOT click any links, share codes, or send money. Hang up or delete it, and call the company using the official number on your card."
    elif verdict == "SUSPICIOUS":
        advice = "CAUTION — Treat this carefully. Verify directly with the person or organization through a trusted phone number before acting."
    else:
        advice = "No obvious automated scam triggers matched, but never share passwords or OTP codes with anyone."

    return done(
        f"Scam check: {verdict.replace('_', ' ')} (risk score {score}/100). {advice}",
        {"verdict": verdict, "risk_score": score, "reasons": reasons, "advice": advice},
    )


def _wellness_file():
    return paths.data_dir() / "wellness_log.json"


@tool(
    "log_wellness_checkin",
    "Record a daily wellness check-in note for the Elder-Care Family Summary (e.g. 'Took morning medication, feeling well').",
    params={"note": {"type": "string", "description": "Short wellness note"}},
    required=("note",),
)
def log_wellness_checkin(note: str):
    f = _wellness_file()
    entries = []
    if f.exists():
        try:
            entries = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            entries = []
    entry = {"ts": time.strftime("%Y-%m-%d %H:%M"), "note": note.strip()[:240]}
    entries.append(entry)
    f.write_text(json.dumps(entries[-100:], indent=2, ensure_ascii=False), encoding="utf-8")
    return done(f"Logged wellness check-in: '{entry['note']}'.")


def get_recent_wellness(limit: int = 10) -> list[dict[str, str]]:
    f = _wellness_file()
    if not f.exists():
        return []
    try:
        return list(reversed(json.loads(f.read_text(encoding="utf-8"))[-limit:]))
    except Exception:
        return []


# ═══════════════════════════════════════ 3. Small Business CRM & Invoices ═
_CRM_LOCK = threading.RLock()


def _crm_db():
    return paths.data_dir() / "crm.sqlite3"


def _connect_crm() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_crm_db()), timeout=10.0)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS clients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            followup_date TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL,
            cipher_json TEXT NOT NULL
        )
        """
    )
    return conn


@tool(
    "add_client_contact",
    "Save or update a client/lead in WALCOM's DPAPI-encrypted business CRM.",
    params={
        "name": {"type": "string", "description": "Client full name"},
        "company": {"type": "string", "description": "Company or organization"},
        "phone": {"type": "string", "description": "Phone number"},
        "email": {"type": "string", "description": "Email address"},
        "followup_date": {"type": "string", "description": "Optional 'YYYY-MM-DD' follow-up date"},
        "notes": {"type": "string", "description": "Initial deal or client notes"},
    },
    required=("name",),
)
def add_client_contact(
    name: str,
    company: str = "",
    phone: str = "",
    email: str = "",
    followup_date: str = "",
    notes: str = "",
):
    clean_name = name.strip()
    if not clean_name:
        return ask("What is the client's name?")
    now = time.strftime("%Y-%m-%d %H:%M")
    record = {
        "name": clean_name,
        "company": company.strip(),
        "phone": phone.strip(),
        "email": email.strip(),
        "notes": ([f"[{now}] {notes.strip()}"] if notes.strip() else []),
    }
    cipher = secrets.protect(json.dumps(record, ensure_ascii=False))
    with _CRM_LOCK, _connect_crm() as conn:
        cur = conn.execute(
            "INSERT INTO clients (followup_date, updated_at, cipher_json) VALUES (?, ?, ?)",
            (followup_date.strip(), now, cipher),
        )
        cid = int(cur.lastrowid or 0)
    return done(f"Saved client '{clean_name}' to encrypted CRM.", {"client_id": cid})


@tool(
    "log_client_note",
    "Append an interaction note (and optional next follow-up date 'YYYY-MM-DD') to an existing CRM client.",
    params={
        "client_name": {"type": "string"},
        "note": {"type": "string"},
        "next_followup_date": {"type": "string", "description": "Optional 'YYYY-MM-DD'"},
    },
    required=("client_name", "note"),
)
def log_client_note(client_name: str, note: str, next_followup_date: str = ""):
    q = client_name.strip().lower()
    now = time.strftime("%Y-%m-%d %H:%M")
    with _CRM_LOCK, _connect_crm() as conn:
        rows = conn.execute("SELECT id, followup_date, cipher_json FROM clients").fetchall()
        for cid, fdate, cipher in rows:
            raw = secrets.unprotect(cipher)
            if not raw:
                continue
            obj = json.loads(raw)
            if q in obj.get("name", "").lower() or q in obj.get("company", "").lower():
                obj.setdefault("notes", []).append(f"[{now}] {note.strip()}")
                new_fdate = next_followup_date.strip() or fdate
                conn.execute(
                    "UPDATE clients SET followup_date = ?, updated_at = ?, cipher_json = ? WHERE id = ?",
                    (new_fdate, now, secrets.protect(json.dumps(obj, ensure_ascii=False)), int(cid)),
                )
                return done(f"Logged note for {obj['name']}.")
    return ask(f"No client matching '{client_name}' found in CRM — call add_client_contact first.")


@tool(
    "list_client_followups",
    "List clients in WALCOM's CRM (set due_only=True to show only clients with follow-ups due today or earlier).",
    params={"due_only": {"type": "boolean", "description": "Default false"}},
)
def list_client_followups(due_only: bool = False):
    today = dt.date.today().isoformat()
    with _CRM_LOCK, _connect_crm() as conn:
        rows = conn.execute(
            "SELECT id, followup_date, updated_at, cipher_json FROM clients ORDER BY followup_date ASC, id DESC"
        ).fetchall()
    out = []
    for cid, fdate, updated, cipher in rows:
        raw = secrets.unprotect(cipher)
        if not raw:
            continue
        if due_only and (not fdate or fdate > today):
            continue
        obj = json.loads(raw)
        out.append(
            {
                "id": int(cid),
                "name": obj.get("name", ""),
                "company": obj.get("company", ""),
                "phone": obj.get("phone", ""),
                "email": obj.get("email", ""),
                "followup_date": fdate,
                "latest_note": (obj.get("notes") or [""])[-1],
            }
        )
    return done(f"{len(out)} CRM client(s) found.", {"clients": out})


def parse_invoice_items(items_description: str) -> list[tuple[str, int, float]]:
    """Parse 'Web Design: 4500; 2x Hosting @ 600' into [(label, qty, unit_price), ...]."""
    rows: list[tuple[str, int, float]] = []
    for part in re.split(r"[;\n]+", items_description):
        seg = part.strip()
        if not seg:
            continue
        # Pattern A: "2x Consulting @ 500" or "2 x Widget: 500"
        m_qty = re.match(r"^(\d+)\s*[x×]\s*(.+?)\s*[@:]\s*([0-9]+(?:\.[0-9]+)?)$", seg, flags=re.I)
        if m_qty:
            rows.append((m_qty.group(2).strip(), int(m_qty.group(1)), float(m_qty.group(3))))
            continue
        # Pattern B: "Website design: 4500" or "Logo - 1200"
        m_simple = re.match(r"^(.+?)\s*[:\-@]\s*\$?R?([0-9]+(?:\.[0-9]+)?)$", seg)
        if m_simple:
            rows.append((m_simple.group(1).strip(), 1, float(m_simple.group(2))))
    return rows


@tool(
    "generate_invoice",
    "Generate a clean, print-ready HTML Invoice or Quote on the Desktop from spoken line items "
    "(e.g. 'Web design: 4500; 2x Hosting @ 300'). Undoable via undo_last_action.",
    params={
        "client_name": {"type": "string"},
        "items_description": {
            "type": "string",
            "description": "Semicolon-separated items like 'Design: 3000; 2x Support @ 500'",
        },
        "doc_type": {"type": "string", "enum": ["Invoice", "Quote"], "description": "Default Invoice"},
        "currency": {"type": "string", "description": "e.g. 'USD', 'ZAR', 'EUR'"},
        "tax_percent": {"type": "number", "description": "VAT/tax percentage, e.g. 15 for South Africa VAT"},
    },
    required=("client_name", "items_description"),
)
def generate_invoice(
    client_name: str,
    items_description: str,
    doc_type: str = "Invoice",
    currency: str = "",
    tax_percent: float = 0.0,
):
    rows = parse_invoice_items(items_description)
    if not rows:
        return ask(
            "Format line items as 'Description: amount; Description: amount' (e.g. 'Consultation: 1500; Setup: 800')."
        )

    s = Settings.load()
    cur = (currency.strip() or s.business_currency or "USD").upper()
    biz = s.business_name.strip() or s.user_name.strip() or "WALCOM Business"
    dtype = "Quote" if (doc_type or "").lower() == "quote" else "Invoice"
    doc_num = f"{dtype[:3].upper()}-{time.strftime('%Y%m%d')}-{uuid.uuid4().hex[:4].upper()}"

    subtotal = sum(qty * price for _lbl, qty, price in rows)
    tax_rate = max(0.0, min(float(tax_percent or 0.0), 100.0))
    tax_amt = round(subtotal * (tax_rate / 100.0), 2)
    total = round(subtotal + tax_amt, 2)

    tr_html = "\n".join(
        f"<tr><td>{html.escape(lbl)}</td><td style='text-align:center'>{qty}</td>"
        f"<td style='text-align:right'>{cur} {price:,.2f}</td>"
        f"<td style='text-align:right'>{cur} {qty * price:,.2f}</td></tr>"
        for lbl, qty, price in rows
    )

    doc_html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{dtype} {doc_num}</title>
<style>
  body {{ font-family: 'Segoe UI', Arial, sans-serif; color: #0f172a; max-width: 760px; margin: 40px auto; padding: 24px; }}
  .hdr {{ display: flex; justify-content: space-between; border-bottom: 3px solid #2563eb; padding-bottom: 16px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 24px; }}
  th, td {{ padding: 10px 12px; border-bottom: 1px solid #e2e8f0; text-align: left; }}
  th {{ background: #f8fafc; font-size: 13px; text-transform: uppercase; color: #475569; }}
  .totals {{ margin-top: 20px; width: 280px; margin-left: auto; }}
  .grand {{ font-size: 18px; font-weight: 700; color: #1d4ed8; border-top: 2px solid #0f172a; padding-top: 8px; }}
</style></head><body>
  <div class="hdr">
    <div><h1 style="margin:0;color:#1d4ed8">{html.escape(dtype.upper())}</h1><div>#{doc_num}</div></div>
    <div style="text-align:right"><strong>{html.escape(biz)}</strong><div>Date: {time.strftime('%Y-%m-%d')}</div></div>
  </div>
  <p style="margin-top:20px"><strong>Bill To:</strong> {html.escape(client_name.strip())}</p>
  <table>
    <thead><tr><th>Description</th><th style="text-align:center">Qty</th><th style="text-align:right">Unit</th><th style="text-align:right">Amount</th></tr></thead>
    <tbody>{tr_html}</tbody>
  </table>
  <div class="totals">
    <div style="display:flex;justify-content:space-between;padding:4px 0"><span>Subtotal:</span><span>{cur} {subtotal:,.2f}</span></div>
    <div style="display:flex;justify-content:space-between;padding:4px 0"><span>Tax ({tax_rate:g}%):</span><span>{cur} {tax_amt:,.2f}</span></div>
    <div class="grand" style="display:flex;justify-content:space-between"><span>Total:</span><span>{cur} {total:,.2f}</span></div>
  </div>
</body></html>
"""

    folder = resolve_path("Desktop/WALCOM Invoices")
    folder.mkdir(parents=True, exist_ok=True)
    out_file = folder / f"{doc_num}.html"
    out_file.write_text(doc_html, encoding="utf-8")
    LEDGER.record("created", f"Generated {dtype} {doc_num}", {"path": str(out_file)})
    return done(
        f"Created {dtype} {doc_num} for {client_name.strip()} — Total: {cur} {total:,.2f} (saved to Desktop/WALCOM Invoices).",
        {"path": str(out_file), "number": doc_num, "total": total, "currency": cur},
    )


# ═══════════════════════════════════════ 4. ROI, Pack & Language Tools ════
@tool(
    "get_roi_summary",
    "Calculate how many commands WALCOM completed and how many hours/minutes it saved the user recently.",
    params={"days": {"type": "integer", "description": "Lookback window in days (default 7)"}},
)
def get_roi_summary(days: int = 7):
    metrics = compute_roi_metrics(days=days)
    return done(
        f"In the last {metrics['window_days']} day(s), WALCOM completed {metrics['completed_actions']} action(s), "
        f"saving an estimated {metrics['minutes_saved']} minutes ({metrics['hours_saved']} hours).",
        metrics,
    )


@tool(
    "switch_vertical_pack",
    "Switch WALCOM's active experience pack: 'general', 'accessibility' (high-contrast & screen-reader harmony), "
    "'elder_care' (Big-Button Senior HUD & Scam Guardian), or 'business' (CRM, Invoices & ROI).",
    params={"pack": {"type": "string", "enum": list(PACKS)}},
    required=("pack",),
)
def switch_vertical_pack(pack: str):
    key = pack.strip().lower()
    if key not in PACKS:
        return ask(f"Choose a pack from: {', '.join(PACKS)}.")
    s = Settings.load()
    s.active_pack = key
    s.save()
    if _PACK_LISTENER:
        try:
            _PACK_LISTENER(key)
        except Exception:
            pass
    return done(f"Switched to {PACKS[key]['title']}.")


@tool(
    "set_language_preference",
    "Set WALCOM's preferred language — supports 'auto', 'en', South African languages ('zu' isiZulu, "
    "'xh' isiXhosa, 'af' Afrikaans, 'st' Sesotho, 'tn' Setswana, 'nso' Sepedi), 'sw', 'fr', 'pt', 'es', 'ar'.",
    params={"language_code": {"type": "string", "enum": list(LANGUAGE_NAMES)}},
    required=("language_code",),
)
def set_language_preference(language_code: str):
    code = language_code.strip().lower()
    if code not in LANGUAGE_NAMES:
        return ask(f"Unsupported language code '{language_code}'.")
    s = Settings.load()
    s.preferred_language = code
    s.save()
    return done(f"Language preference set to {LANGUAGE_NAMES[code]}.")
