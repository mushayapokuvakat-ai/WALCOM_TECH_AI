"""Voice & UI tools for WALCOM's Real-Time Interactive Document Tutor & Quiz Generator."""
from __future__ import annotations

import json
import re
import time

from ..settings import Settings
from ..tutor import TUTOR
from ..undo import LEDGER
from .base import ask, done, failed, tool
from .files import resolve_path, wrap_untrusted


@tool(
    "start_document_tutor",
    "Open a student's or trainee's document (.pdf, .docx, .pptx, .txt, .md), extract every topic into an "
    "ordered syllabus, and begin teaching Topic 1 interactively in real time.",
    params={"path": {"type": "string", "description": "File path or spoken path like 'Desktop/Macroeconomics.pdf'"}},
    required=("path",),
)
def start_document_tutor(path: str):
    clean = path.strip()
    if not clean:
        return ask("Which document should I open and start teaching?")
    try:
        sess = TUTOR.load_document(clean)
    except FileNotFoundError as e:
        return ask(str(e))
    except Exception as e:
        return failed(f"Couldn't load study document: {e}")

    first = sess.topics[0]
    syllabus = [f"Topic {t.index}: {t.title}" for t in sess.topics]
    return done(
        f"Loaded '{sess.doc_title}' with {len(sess.topics)} topic(s). Ready to teach Topic 1: '{first.title}'.",
        {
            "document": sess.doc_title,
            "total_topics": len(sess.topics),
            "syllabus": syllabus,
            "current_topic_number": 1,
            "current_topic_title": first.title,
            "current_topic_material": wrap_untrusted(first.content, sess.doc_title),
            "instruction": (
                "Briefly announce the topic list, then immediately begin teaching Topic 1 clearly "
                "and invite the student to ask questions at any moment."
            ),
        },
    )


@tool(
    "advance_study_topic",
    "Move to the next, previous, or a specific numbered topic in the active Document Tutor session.",
    params={
        "direction": {
            "type": "string",
            "enum": ["next", "previous", "jump"],
            "description": "Default 'next' (marks current topic completed and moves forward)",
        },
        "topic_number": {"type": "integer", "description": "1-based topic number when direction='jump'"},
    },
)
def advance_study_topic(direction: str = "next", topic_number: int = 1):
    sess = TUTOR.load_session()
    if sess is None or not sess.topics:
        return ask("No document is currently open in the Tutor. Ask me to open a PDF, Word, or PowerPoint file first.")

    d = (direction or "next").lower()
    if d == "next":
        if sess.current_index >= len(sess.topics):
            TUTOR.set_topic(len(sess.topics), mark_previous_done=True)
            return done(
                f"Congratulations! All {len(sess.topics)} topics in '{sess.doc_title}' are complete. "
                "Offer to generate a practice quiz or export Word revision notes."
            )
        topic = TUTOR.step_topic(1)
    elif d == "previous":
        topic = TUTOR.step_topic(-1)
    else:
        topic = TUTOR.set_topic(int(topic_number or 1), mark_previous_done=False)

    assert topic is not None
    return done(
        f"Now on Topic {topic.index} of {len(sess.topics)}: '{topic.title}'.",
        {
            "topic_number": topic.index,
            "total_topics": len(sess.topics),
            "title": topic.title,
            "material": wrap_untrusted(topic.content, sess.doc_title),
            "instruction": "Begin teaching this topic clearly and invite questions.",
        },
    )


@tool("get_study_progress", "Show the active study document's topic list and which topics the student has completed.")
def get_study_progress():
    sess = TUTOR.load_session()
    if sess is None:
        return ask("No study session is active yet.")
    done_cnt = sum(1 for t in sess.topics if t.completed)
    pct = round((done_cnt / max(1, len(sess.topics))) * 100)
    return done(
        f"Studying '{sess.doc_title}': {done_cnt}/{len(sess.topics)} topics completed ({pct}%), currently on Topic {sess.current_index}.",
        {
            "document": sess.doc_title,
            "active": sess.active,
            "current_topic": sess.current_index,
            "percent_complete": pct,
            "topics": [
                {"number": t.index, "title": t.title, "completed": t.completed}
                for t in sess.topics
            ],
        },
    )


@tool("stop_document_tutor", "Pause/exit the active Document Tutor session while saving progress.")
def stop_document_tutor():
    TUTOR.stop_session()
    return done("Paused the study session. Progress is saved whenever you want to resume.")


@tool(
    "generate_study_quiz",
    "Generate an interactive practice quiz / exam questions (with model answers) from the uploaded study "
    "document so you can test the student orally or save a practice test.",
    params={
        "num_questions": {"type": "integer", "description": "Number of questions (3–10, default 5)"},
        "topic_number": {"type": "integer", "description": "Optional specific topic number; 0 = all topics"},
    },
)
def generate_study_quiz(num_questions: int = 5, topic_number: int = 0):
    sess = TUTOR.load_session()
    if sess is None or not sess.topics:
        return ask("Upload or open a study document first before generating a quiz.")

    n = max(2, min(int(num_questions or 5), 10))
    t_num = int(topic_number or 0)
    if 1 <= t_num <= len(sess.topics):
        chosen_topics = [sess.topics[t_num - 1]]
    else:
        chosen_topics = sess.topics[:6]

    combined = "\n\n".join(f"[Topic {t.index}: {t.title}]\n{t.content[:1800]}" for t in chosen_topics)

    # Try Gemini Flash for rich syllabus-accurate questions; deterministic fallback if offline
    questions: list[dict] = []
    api_key = Settings.load().api_key
    if api_key and Settings.load().engine_mode != "offline":
        try:
            from google import genai

            client = genai.Client(api_key=api_key)
            prompt = (
                f"Create {n} clear exam/practice questions from the study material below.\n"
                "Return ONLY a JSON array: "
                '[{"question": "...", "options": ["A) ...", "B) ...", "C) ...", "D) ..."], '
                '"answer": "A", "explanation": "..."}]\n\n'
                f"[STUDY_MATERIAL]\n{combined[:9000]}\n[/STUDY_MATERIAL]"
            )
            resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
            m = re.search(r"\[.*\]", resp.text or "", flags=re.DOTALL)
            if m:
                questions = json.loads(m.group(0))
        except Exception:
            questions = []

    if not questions:
        for t in chosen_topics[:n]:
            first_sent = t.content.splitlines()[0][:180]
            questions.append(
                {
                    "question": f"Explain the core concept and importance of '{t.title}'.",
                    "key_point": first_sent,
                }
            )

    return done(
        f"Prepared {len(questions)} practice quiz question(s) on '{sess.doc_title}'. Ask Question 1 aloud and wait for the student's answer!",
        {"document": sess.doc_title, "quiz": questions},
    )


@tool(
    "export_study_notes_docx",
    "Export clean Microsoft Word (.docx) revision notes summarizing every topic of the active study document onto Desktop.",
)
def export_study_notes_docx():
    import docx

    sess = TUTOR.load_session()
    if sess is None or not sess.topics:
        return ask("Open a study document first before exporting revision notes.")

    doc = docx.Document()
    doc.add_heading(f"Study & Revision Guide: {sess.doc_title}", level=0)
    doc.add_paragraph(f"Prepared with WALCOM™ Document Tutor · {time.strftime('%Y-%m-%d')}")

    for t in sess.topics:
        status = " [Completed]" if t.completed else ""
        doc.add_heading(f"Topic {t.index}: {t.title}{status}", level=1)
        # Include concise key paragraphs/bullets
        paras = [p.strip() for p in t.content.splitlines() if len(p.strip()) > 20][:6]
        for p in paras:
            doc.add_paragraph(p[:350], style="List Bullet")

    folder = resolve_path("Desktop/WALCOM Study Notes")
    folder.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^A-Za-z0-9_\-]+", "_", sess.doc_title)[:45] or "Study_Notes"
    out_path = folder / f"{safe_name}_Notes.docx"
    doc.save(str(out_path))
    LEDGER.record("created", f"Exported study notes {out_path.name}", {"path": str(out_path)})
    return done(f"Saved Word revision guide to Desktop/WALCOM Study Notes/{out_path.name}.", {"path": str(out_path)})
