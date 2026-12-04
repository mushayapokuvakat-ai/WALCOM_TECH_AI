"""Voice tools for launching, checking, reading, and cancelling background Deep Research tasks."""
from __future__ import annotations

from ..research import RESEARCH
from .base import ask, done, tool


@tool(
    "start_deep_research",
    "Start a background Deep Research agent on a topic while the conversation continues. "
    "Reads full web sources, checks every quote in code, writes a cited Markdown report, and announces when ready.",
    params={
        "topic": {"type": "string", "description": "Topic or question to research"},
        "budget_minutes": {"type": "number", "description": "Time budget in minutes (1–15, default 3)"},
    },
    required=("topic",),
)
def start_deep_research(topic: str, budget_minutes: float = 3.0):
    clean = topic.strip()
    if not clean:
        return ask("What topic should I research?")
    task = RESEARCH.start_research(clean, budget_minutes=budget_minutes)
    return done(
        f"Started background research on '{task.topic}' (task {task.id}, ~{task.budget_minutes:g} min budget). "
        "I'll announce it when the cited report is ready.",
        {"task_id": task.id, "status": task.status},
    )


@tool(
    "get_research_status",
    "Check the progress or results of running and completed background research tasks.",
    params={"task_id": {"type": "string", "description": "Optional task ID; empty lists recent tasks"}},
)
def get_research_status(task_id: str = ""):
    if task_id.strip():
        t = RESEARCH.load_task(task_id.strip())
        if t is None:
            return ask(f"No research task found with ID '{task_id}'.")
        return done(
            f"Task {t.id} ('{t.topic}'): {t.status} — {t.stage_detail}",
            {
                "id": t.id,
                "topic": t.topic,
                "status": t.status,
                "detail": t.stage_detail,
                "report_path": t.report_path,
                "summary": t.summary,
            },
        )

    tasks = RESEARCH.list_tasks(10)
    return done(
        f"{len(tasks)} recent research task(s).",
        {
            "tasks": [
                {
                    "id": t.id,
                    "topic": t.topic,
                    "status": t.status,
                    "detail": t.stage_detail,
                    "report_path": t.report_path,
                }
                for t in tasks
            ]
        },
    )


@tool(
    "cancel_research_task",
    "Stop a running background research task by ID (or omit task_id to stop the latest running task).",
    params={"task_id": {"type": "string", "description": "Optional task ID"}},
)
def cancel_research_task(task_id: str = ""):
    tid = task_id.strip()
    if not tid:
        running = [t for t in RESEARCH.list_tasks(10) if t.status in ("queued", "planning", "reading", "writing")]
        if not running:
            return ask("There is no active research task running right now.")
        tid = running[0].id
    if RESEARCH.cancel(tid):
        return done(f"Cancelled research task {tid}.")
    return ask(f"Task '{tid}' was not running or does not exist.")
