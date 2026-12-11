"""Enterprise & Institutional Suite for WALCOM v2.0:
  1. Microsoft Word (.docx) Authoring Studio (headless + live Word launch, with Undo)
  2. Voice Meeting Minutes & Action-Item .docx Generator (+ optional follow-up email draft)
  3. Excel (.xlsx) & CSV Voice Data Analyst (+ optional Word executive summary)
  4. Company / Institution Local Folder SOP & Safety Manual Knowledge-Base Q&A
"""
from __future__ import annotations

import csv
import math
import os
import re
import statistics
import time
from collections import Counter
from pathlib import Path
from typing import Any

from ..email_client import EMAILS, EmailDraft
from ..settings import Settings
from ..tutor import extract_document_sections
from ..undo import LEDGER, backup_dir
from .base import ask, done, failed, tool
from .files import resolve_path, wrap_untrusted


# ═══════════════════════════════════════════ 1. Word (.docx) Studio ═══════
def _populate_docx_from_markdown(doc, body_text: str) -> None:
    """Render clean headings (#, ##), bullet lists (- / *), numbered lists, and | tables into python-docx."""
    lines = body_text.splitlines()
    table_buf: list[list[str]] = []

    def _flush_table() -> None:
        nonlocal table_buf
        if not table_buf:
            return
        cols = max(len(r) for r in table_buf)
        tbl = doc.add_table(rows=len(table_buf), cols=cols)
        tbl.style = "Table Grid"
        for r_idx, row_cells in enumerate(table_buf):
            for c_idx in range(cols):
                val = row_cells[c_idx] if c_idx < len(row_cells) else ""
                tbl.cell(r_idx, c_idx).text = val
        table_buf = []

    for raw in lines:
        s = raw.strip()
        if s.startswith("|") and s.endswith("|") and len(s) > 2:
            cells = [c.strip() for c in s.strip("|").split("|")]
            # Skip markdown separator rows like |---|---|
            if all(set(c) <= {"-", ":"} for c in cells if c):
                continue
            table_buf.append(cells)
            continue

        _flush_table()
        if not s:
            continue
        if s.startswith("### "):
            doc.add_heading(s[4:].strip(), level=3)
        elif s.startswith("## "):
            doc.add_heading(s[3:].strip(), level=2)
        elif s.startswith("# "):
            doc.add_heading(s[2:].strip(), level=1)
        elif s.startswith(("- ", "* ", "• ")):
            doc.add_paragraph(s[2:].strip(), style="List Bullet")
        elif re.match(r"^\d+[\.\)]\s+", s):
            cleaned = re.sub(r"^\d+[\.\)]\s+", "", s)
            doc.add_paragraph(cleaned, style="List Number")
        else:
            doc.add_paragraph(s)

    _flush_table()


@tool(
    "write_word_document",
    "Create or append to a formatted Microsoft Word (.docx) document (supports headings, bullets, numbered "
    "lists, and tables). Works remotely in the background even when Word isn't open, or opens it live in Word.",
    params={
        "path": {
            "type": "string",
            "description": "Target .docx path, e.g. 'Desktop/Proposal.docx'",
        },
        "title": {"type": "string", "description": "Document title heading (used when creating or replacing)"},
        "content": {
            "type": "string",
            "description": "Structured body text (use '# Heading', '- bullet', or '| col1 | col2 |' for tables)",
        },
        "append": {"type": "boolean", "description": "True to append new sections to an existing .docx"},
        "open_in_word": {"type": "boolean", "description": "True to open the saved .docx on desktop"},
    },
    required=("path", "content"),
)
def write_word_document(
    path: str,
    content: str,
    title: str = "",
    append: bool = False,
    open_in_word: bool = False,
):
    import shutil
    import uuid
    import docx

    target = resolve_path(path)
    if target.suffix.lower() != ".docx":
        target = target.with_suffix(".docx")

    existed = target.exists()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if existed:
            bkp = backup_dir() / f"{uuid.uuid4().hex[:8]}_{target.name}"
            shutil.copy2(str(target), str(bkp))
            doc = docx.Document(str(target)) if append else docx.Document()
            if not append and title.strip():
                doc.add_heading(title.strip(), level=0)
            _populate_docx_from_markdown(doc, content)
            doc.save(str(target))
            LEDGER.record("overwrite", f"Updated Word doc {target.name}", {"path": str(target), "backup": str(bkp)})
        else:
            doc = docx.Document()
            if title.strip():
                doc.add_heading(title.strip(), level=0)
            _populate_docx_from_markdown(doc, content)
            doc.save(str(target))
            LEDGER.record("created", f"Created Word doc {target.name}", {"path": str(target)})
    except Exception as e:
        return failed(f"Couldn't write Word document '{target.name}': {e}")

    if open_in_word:
        try:
            os.startfile(str(target))  # noqa: S606
        except OSError:
            pass

    verb = "Appended to" if (existed and append) else ("Updated" if existed else "Created")
    return done(f"{verb} Word document '{target.name}'.", {"path": str(target)})


# ═══════════════════════════════════════════ 2. Meeting Minutes Generator ═
@tool(
    "create_meeting_minutes",
    "Generate a structured corporate Microsoft Word (.docx) Meeting Minutes document (Summary, Decisions, "
    "Action Items & Owners) on Desktop, and optionally stage a follow-up email draft.",
    params={
        "meeting_title": {"type": "string", "description": "Title of the meeting"},
        "notes_or_transcript": {"type": "string", "description": "Key discussion points, decisions, and action items"},
        "attendees": {"type": "string", "description": "Comma-separated attendee names"},
        "draft_email_to": {"type": "string", "description": "Optional recipient email to stage a follow-up draft"},
    },
    required=("meeting_title", "notes_or_transcript"),
)
def create_meeting_minutes(
    meeting_title: str,
    notes_or_transcript: str,
    attendees: str = "",
    draft_email_to: str = "",
):
    import docx

    title = meeting_title.strip() or "Team Meeting"
    date_str = time.strftime("%Y-%m-%d %H:%M")

    doc = docx.Document()
    doc.add_heading(f"Minutes of Meeting: {title}", level=0)
    doc.add_paragraph(f"Date & Time: {date_str}")
    if attendees.strip():
        doc.add_paragraph(f"Attendees: {attendees.strip()}")
    doc.add_heading("Discussion & Action Summary", level=1)
    _populate_docx_from_markdown(doc, notes_or_transcript)

    folder = resolve_path("Desktop/WALCOM Minutes")
    folder.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^A-Za-z0-9_\-]+", "_", title)[:40] or "Meeting"
    out_path = folder / f"{time.strftime('%Y%m%d')}_{slug}_Minutes.docx"
    doc.save(str(out_path))
    LEDGER.record("created", f"Created meeting minutes {out_path.name}", {"path": str(out_path)})

    email_note = ""
    if draft_email_to.strip() and Settings.load().email_access_consent:
        EMAILS.save_draft(
            EmailDraft(
                action="new",
                to=draft_email_to.strip(),
                cc="",
                subject=f"Meeting Minutes: {title} ({time.strftime('%Y-%m-%d')})",
                body=f"Hello,\n\nHere is the summary from today's meeting ({title}):\n\n{notes_or_transcript.strip()}\n\nRegards",
                revision=1,
            )
        )
        email_note = f" Also staged a follow-up email draft to {draft_email_to.strip()} for your review."

    return done(
        f"Saved Word meeting minutes to Desktop/WALCOM Minutes/{out_path.name}.{email_note}",
        {"path": str(out_path)},
    )


# ═══════════════════════════════════════════ 3. Excel & CSV Analyst ═══════
def _load_tabular_rows(file_path: Path, sheet_name: str = "") -> tuple[str, list[str], list[list[Any]]]:
    ext = file_path.suffix.lower()
    if ext == ".csv":
        with open(file_path, "r", encoding="utf-8", errors="replace", newline="") as f:
            reader = list(csv.reader(f))
        if not reader:
            return "CSV", [], []
        return file_path.name, [str(h).strip() for h in reader[0]], reader[1:]

    if ext in (".xlsx", ".xlsm"):
        import openpyxl

        wb = openpyxl.load_workbook(str(file_path), data_only=True, read_only=True)
        try:
            ws = wb[sheet_name] if (sheet_name and sheet_name in wb.sheetnames) else wb.active
            rows = [list(r) for r in ws.iter_rows(values_only=True)]
            active_title = ws.title
        finally:
            wb.close()
        non_empty = [r for r in rows if any(cell is not None and str(cell).strip() != "" for cell in r)]
        if not non_empty:
            return active_title, [], []
        headers = [str(h if h is not None else f"Col_{i+1}").strip() for i, h in enumerate(non_empty[0])]
        return active_title, headers, non_empty[1:]

    raise ValueError(f"Unsupported spreadsheet type '{ext}' (use .xlsx or .csv).")


@tool(
    "analyze_spreadsheet",
    "Read and analyze an Excel (.xlsx) or CSV (.csv) spreadsheet — computes column totals, averages, "
    "min/max, and sample rows so you can answer business/finance/mining/school data questions, and "
    "optionally exports a Word (.docx) executive summary.",
    params={
        "path": {"type": "string", "description": "Path to .xlsx or .csv file, e.g. 'Desktop/Q4_Production.xlsx'"},
        "sheet_name": {"type": "string", "description": "Optional Excel worksheet tab name"},
        "export_docx_summary": {"type": "boolean", "description": "True to also write a .docx summary table on Desktop"},
    },
    required=("path",),
)
def analyze_spreadsheet(path: str, sheet_name: str = "", export_docx_summary: bool = False):
    p = resolve_path(path)
    if not p.exists():
        return ask(f"Spreadsheet '{p}' was not found.")
    try:
        tab_name, headers, data_rows = _load_tabular_rows(p, sheet_name=sheet_name.strip())
    except Exception as e:
        return failed(f"Couldn't read spreadsheet '{p.name}': {e}")

    if not headers:
        return done(f"'{p.name}' ({tab_name}) is empty.", {"rows": 0})

    col_stats: list[dict[str, Any]] = []
    for c_idx, h_name in enumerate(headers[:25]):
        nums: list[float] = []
        for r in data_rows:
            if c_idx >= len(r) or r[c_idx] is None:
                continue
            val = r[c_idx]
            if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val)):
                nums.append(float(val))
            elif isinstance(val, str):
                cleaned = val.strip().replace(",", "").lstrip("$R€£")
                try:
                    num = float(cleaned)
                    if math.isfinite(num):
                        nums.append(num)
                except ValueError:
                    pass
        if nums:
            col_stats.append(
                {
                    "column": h_name,
                    "count": len(nums),
                    "sum": round(sum(nums), 2),
                    "mean": round(statistics.mean(nums), 2),
                    "min": round(min(nums), 2),
                    "max": round(max(nums), 2),
                }
            )

    preview_rows = [
        [str(c)[:60] if c is not None else "" for c in row[:15]]
        for row in data_rows[:20]
    ]

    docx_path = ""
    if export_docx_summary:
        md_lines = [
            f"Source file: {p.name} (Sheet: {tab_name}, {len(data_rows)} data rows)",
            "## Numeric Column Metrics",
            "| Column | Count | Sum | Average | Min | Max |",
            "|---|---|---|---|---|---|",
        ]
        for cs in col_stats:
            md_lines.append(
                f"| {cs['column']} | {cs['count']} | {cs['sum']:,.2f} | {cs['mean']:,.2f} | {cs['min']:,.2f} | {cs['max']:,.2f} |"
            )
        out_doc = resolve_path(f"Desktop/{p.stem}_Executive_Summary.docx")
        res = write_word_document(str(out_doc), "\n".join(md_lines), title=f"Spreadsheet Summary: {p.stem}")
        if res.status == "done":
            docx_path = str(out_doc)

    payload = {
        "file": p.name,
        "sheet": tab_name,
        "row_count": len(data_rows),
        "columns": headers,
        "numeric_metrics": col_stats,
        "sample_rows": preview_rows,
        "exported_docx": docx_path,
    }
    return done(
        f"Analyzed '{p.name}' ({len(data_rows)} rows, {len(headers)} columns, {len(col_stats)} numeric column(s)).",
        {"analysis": wrap_untrusted(str(payload), f"spreadsheet:{p.name}")},
    )


# ═══════════════════════════════════════════ 4. Company SOP Knowledge Base ═
@tool(
    "ask_company_knowledge_base",
    "Search across a local company or institutional folder of PDFs, Word (.docx), PowerPoint (.pptx), "
    "and text manuals/SOPs to answer policy, safety, HR, or academic questions with exact document citations.",
    params={
        "question": {"type": "string", "description": "Question or keywords to look up across the manuals"},
        "folder": {
            "type": "string",
            "description": "Optional folder path; defaults to the configured Company Knowledge Base folder or Desktop",
        },
    },
    required=("question",),
)
def ask_company_knowledge_base(question: str, folder: str = ""):
    q = question.strip()
    if not q:
        return ask("What policy or SOP question should I look up?")

    cfg_folder = folder.strip() or Settings.load().company_kb_folder.strip() or "Desktop"
    root = resolve_path(cfg_folder)
    if not root.exists() or not root.is_dir():
        return ask(f"Knowledge-base folder '{root}' does not exist. Set it in SETTINGS or specify a folder.")

    q_tokens = [tok for tok in re.findall(r"[a-z0-9]{3,}", q.lower())]
    if not q_tokens:
        return ask("Use at least one descriptive keyword in your question.")

    supported = {".pdf", ".docx", ".pptx", ".txt", ".md"}
    doc_files: list[Path] = []
    for cur_dir, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in (".venv", "node_modules", "__pycache__")]
        for fn in files:
            fp = Path(cur_dir) / fn
            if fp.suffix.lower() in supported:
                doc_files.append(fp)
                if len(doc_files) >= 35:
                    break
        if len(doc_files) >= 35:
            break

    if not doc_files:
        return ask(f"No PDF, Word, PowerPoint, or text manuals were found inside '{root}'.")

    scored_passages: list[tuple[float, str, str, str]] = []
    for fp in doc_files:
        try:
            _title, sections = extract_document_sections(fp)
        except Exception:
            continue
        for sec_head, sec_body in sections:
            bag = Counter(re.findall(r"[a-z0-9]{3,}", f"{sec_head} {sec_body}".lower()))
            score = sum((2.5 if tok in sec_head.lower() else 1.0) * min(4, bag[tok]) for tok in q_tokens if bag[tok])
            if score > 0:
                scored_passages.append((score, fp.name, sec_head, sec_body[:1400]))

    scored_passages.sort(key=lambda item: -item[0])
    top = [
        {"document": fn, "section": head, "excerpt": wrap_untrusted(body, f"sop:{fn}")}
        for _sc, fn, head, body in scored_passages[:5]
    ]
    return done(
        f"Searched {len(doc_files)} manual(s) in '{root.name}' and found {len(top)} cited passage(s).",
        {"folder": str(root), "citations": top},
    )
