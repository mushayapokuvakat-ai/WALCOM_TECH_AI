"""Interactive Real-Time Document Tutor & Syllabus Engine for WALCOM v2.0.

Parses .pdf, .docx, .pptx, .txt, and .md files into an ordered list of teachable
topics, tracks mastery across sessions, injects the active topic directly into
the real-time voice session context for instant Q&A interruptions, generates
practice quizzes, and exports .docx revision sheets.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from . import paths
from .tools.files import resolve_path, wrap_untrusted


def _state_file() -> Path:
    return paths.data_dir() / "study_session.json"


# ═══════════════════════════════════════════ Multi-Format Document Reader ═
def extract_document_sections(file_path: Path) -> tuple[str, list[tuple[str, str]]]:
    """Extract (doc_title, [(section_heading, section_body), ...]) from PDF, DOCX, PPTX, or TXT/MD."""
    ext = file_path.suffix.lower()
    title = file_path.stem.replace("_", " ").strip()

    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(file_path))
        pages: list[str] = []
        for idx, page in enumerate(reader.pages):
            txt = (page.extract_text() or "").strip()
            if txt:
                pages.append(f"[Page {idx + 1}]\n{txt}")
        full_text = "\n\n".join(pages)
        return title, _split_text_into_topics(full_text)

    if ext == ".docx":
        import docx

        doc = docx.Document(str(file_path))
        sections: list[tuple[str, list[str]]] = []
        cur_head = "Introduction"
        cur_buf: list[str] = []
        for para in doc.paragraphs:
            t = para.text.strip()
            if not t:
                continue
            style_name = (para.style.name if para.style else "").lower()
            if "heading" in style_name or "title" in style_name or _looks_like_heading(t):
                if cur_buf:
                    sections.append((cur_head, cur_buf))
                    cur_buf = []
                cur_head = t[:100]
            else:
                cur_buf.append(t)
        for tbl in doc.tables:
            rows_txt = []
            for row in tbl.rows[:30]:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                if any(cells):
                    rows_txt.append(" | ".join(cells))
            if rows_txt:
                cur_buf.append("\n".join(rows_txt))
        if cur_buf:
            sections.append((cur_head, cur_buf))
        if len(sections) >= 2:
            return title, [(h, "\n".join(b)) for h, b in sections]
        joined = "\n\n".join("\n".join(b) for _h, b in sections)
        return title, _split_text_into_topics(joined)

    if ext == ".pptx":
        from pptx import Presentation

        prs = Presentation(str(file_path))
        slides_out: list[tuple[str, str]] = []
        for idx, slide in enumerate(prs.slides):
            s_title = ""
            if slide.shapes.title and slide.shapes.title.text:
                s_title = slide.shapes.title.text.strip()
            chunks: list[str] = []
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False):
                    txt = shape.text_frame.text.strip()
                    if txt and txt != s_title:
                        chunks.append(txt)
            body = "\n".join(chunks).strip()
            if s_title or body:
                slides_out.append((s_title or f"Slide {idx + 1}", body or s_title))
        return title, _merge_tiny_sections(slides_out, min_chars=80)

    # Plain text / Markdown / code / CSV
    raw = file_path.read_text(encoding="utf-8", errors="replace")
    return title, _split_text_into_topics(raw)


_HEADING_RE = re.compile(
    r"^(?:#{1,4}\s+.+|(?:chapter|topic|unit|module|lecture|section|part)\s+\d+[:.\-\s].*|\d+(?:\.\d+)?\s+[A-Z][^\n]{3,80})$",
    flags=re.IGNORECASE,
)


def _looks_like_heading(line: str) -> bool:
    s = line.strip()
    if len(s) < 4 or len(s) > 90:
        return False
    if _HEADING_RE.match(s):
        return True
    if s.isupper() and 5 <= len(s) <= 70 and any(c.isalpha() for c in s):
        return True
    return False


def _split_text_into_topics(text: str, target_chars: int = 2400) -> list[tuple[str, str]]:
    clean = text.strip()
    if not clean:
        return []

    raw_sections: list[tuple[str, list[str]]] = []
    cur_head = "Overview & Core Concepts"
    cur_lines: list[str] = []

    for line in clean.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if _looks_like_heading(stripped) and not stripped.startswith("[Page "):
            if cur_lines:
                raw_sections.append((cur_head.lstrip("# ").strip(), cur_lines))
                cur_lines = []
            cur_head = stripped.lstrip("# ").strip()
        else:
            cur_lines.append(stripped)
    if cur_lines:
        raw_sections.append((cur_head, cur_lines))

    merged = _merge_tiny_sections([(h, "\n".join(ls)) for h, ls in raw_sections])
    # If one giant section had no headings, split cleanly into numbered study topics
    final_topics: list[tuple[str, str]] = []
    for head, body in merged:
        if len(body) <= target_chars * 1.6:
            final_topics.append((head, body))
        else:
            paras = [p.strip() for p in re.split(r"\n{2,}|(?<=[.!?])\s+(?=[A-Z\[])", body) if p.strip()]
            chunk: list[str] = []
            chunk_len = 0
            part_num = 1
            for p in paras:
                if chunk and chunk_len + len(p) > target_chars:
                    suffix = f" (Part {part_num})" if part_num > 1 or len(body) > target_chars else ""
                    final_topics.append((f"{head}{suffix}", "\n".join(chunk)))
                    chunk = [p]
                    chunk_len = len(p)
                    part_num += 1
                else:
                    chunk.append(p)
                    chunk_len += len(p)
            if chunk:
                suffix = f" (Part {part_num})" if part_num > 1 else ""
                final_topics.append((f"{head}{suffix}", "\n".join(chunk)))

    return final_topics[:30]


def _merge_tiny_sections(sections: list[tuple[str, str]], min_chars: int = 320) -> list[tuple[str, str]]:
    if not sections:
        return []
    out: list[tuple[str, str]] = []
    buf_head = ""
    buf_body = ""
    for head, body in sections:
        if not buf_body:
            buf_head, buf_body = head, body
        elif len(buf_body) < min_chars:
            buf_body = buf_body + f"\n\n[{head}]\n" + body
        else:
            out.append((buf_head, buf_body))
            buf_head, buf_body = head, body
    if buf_body:
        out.append((buf_head, buf_body))
    return out


# ═══════════════════════════════════════════ Active Tutor State ═══════════
@dataclass
class StudyTopic:
    index: int          # 1-based
    title: str
    content: str
    completed: bool = False


@dataclass
class StudySession:
    doc_path: str
    doc_title: str
    started_at: str
    current_index: int = 1      # 1-based
    active: bool = True
    topics: list[StudyTopic] = field(default_factory=list)


class TutorManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._listener: Callable[[], None] | None = None

    def set_listener(self, fn: Callable[[], None] | None) -> None:
        self._listener = fn

    def _notify(self) -> None:
        if self._listener:
            try:
                self._listener()
            except Exception:
                pass

    def load_session(self) -> StudySession | None:
        f = _state_file()
        if not f.exists():
            return None
        try:
            raw = json.loads(f.read_text(encoding="utf-8"))
            raw["topics"] = [StudyTopic(**t) for t in (raw.get("topics") or [])]
            return StudySession(**raw)
        except Exception:
            return None

    def save_session(self, sess: StudySession | None) -> None:
        with self._lock:
            f = _state_file()
            if sess is None:
                f.unlink(missing_ok=True)
            else:
                tmp = f.with_suffix(".tmp")
                tmp.write_text(json.dumps(asdict(sess), indent=2, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, f)
        self._notify()

    def load_document(self, path_str: str) -> StudySession:
        p = resolve_path(path_str)
        if not p.exists() or p.is_dir():
            raise FileNotFoundError(f"Document not found: {p}")
        title, raw_topics = extract_document_sections(p)
        if not raw_topics:
            raise ValueError(f"No readable text found inside '{p.name}' (it may be an image-only scan).")

        topics = [
            StudyTopic(index=i + 1, title=t_head[:110], content=t_body[:5000])
            for i, (t_head, t_body) in enumerate(raw_topics)
        ]
        sess = StudySession(
            doc_path=str(p),
            doc_title=title,
            started_at=time.strftime("%Y-%m-%d %H:%M"),
            current_index=1,
            active=True,
            topics=topics,
        )
        self.save_session(sess)
        return sess

    def set_topic(self, topic_number: int, mark_previous_done: bool = False) -> StudyTopic | None:
        with self._lock:
            sess = self.load_session()
            if sess is None or not sess.topics:
                return None
            if mark_previous_done and 1 <= sess.current_index <= len(sess.topics):
                sess.topics[sess.current_index - 1].completed = True
            idx = max(1, min(int(topic_number), len(sess.topics)))
            sess.current_index = idx
            sess.active = True
            self.save_session(sess)
            return sess.topics[idx - 1]

    def step_topic(self, delta: int = 1) -> StudyTopic | None:
        sess = self.load_session()
        if sess is None or not sess.topics:
            return None
        return self.set_topic(sess.current_index + delta, mark_previous_done=(delta > 0))

    def stop_session(self) -> None:
        sess = self.load_session()
        if sess is not None:
            sess.active = False
            self.save_session(sess)

    def prompt_context(self) -> str:
        """Return active lesson context so real-time voice Q&A is grounded in the exact topic."""
        sess = self.load_session()
        if sess is None or not sess.active or not sess.topics:
            return ""
        cur = sess.topics[max(0, min(sess.current_index - 1, len(sess.topics) - 1))]
        outline = ", ".join(
            f"{t.index}. {t.title}" + (" [DONE]" if t.completed else (" [CURRENT]" if t.index == cur.index else ""))
            for t in sess.topics
        )
        return (
            f"\nACTIVE STUDENT TUTOR SESSION: '{sess.doc_title}' ({len(sess.topics)} topics)\n"
            f"SYLLABUS: {outline}\n"
            f"CURRENT TOPIC ({cur.index}/{len(sess.topics)}): {cur.title}\n"
            "TUTORING RULES:\n"
            "- Teach the CURRENT TOPIC clearly, conversationally, and step-by-step.\n"
            "- Welcome real-time questions and interruptions from the student at any time, answering from the document.\n"
            "- Before moving on, check understanding with one short question, then call advance_study_topic.\n"
            f"{wrap_untrusted(cur.content[:3200], f'study_doc:{sess.doc_title}')}\n"
        )


TUTOR = TutorManager()
