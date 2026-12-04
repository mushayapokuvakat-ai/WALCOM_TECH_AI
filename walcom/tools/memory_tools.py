"""Voice tools for WALCOM's encrypted persistent memory."""
from __future__ import annotations

from ..memory import CATEGORIES, MEMORY
from .base import ask, done, failed, tool


@tool(
    "remember_fact",
    "Save an important personal fact, preference, city, contact detail, or project context so WALCOM "
    "remembers it across future sessions (stored locally, encrypted with Windows DPAPI).",
    params={
        "fact": {
            "type": "string",
            "description": "Concise self-contained fact, e.g. 'Home city is Johannesburg' or 'Prefers concise summaries'",
        },
        "category": {
            "type": "string",
            "enum": list(CATEGORIES),
            "description": "Default general",
        },
    },
    required=("fact",),
)
def remember_fact(fact: str, category: str = "general"):
    clean = fact.strip()
    if not clean:
        return ask("What would you like me to remember?")
    try:
        item = MEMORY.add(clean, category)
    except Exception as e:
        return failed(f"Couldn't save memory: {e}")
    return done(f"Remembered ({item.category}): {item.fact}", {"id": item.id})


@tool(
    "recall_memories",
    "Search WALCOM's encrypted long-term memory for facts about the user, their preferences, contacts, or projects.",
    params={"query": {"type": "string", "description": "Keyword to search for; leave empty to list recent memories"}},
)
def recall_memories(query: str = ""):
    hits = MEMORY.search(query, limit=25)
    return done(
        f"Found {len(hits)} stored memory item(s).",
        {
            "memories": [
                {"id": m.id, "category": m.category, "fact": m.fact, "updated": m.updated_at}
                for m in hits
            ]
        },
    )


@tool(
    "forget_memory",
    "Delete a stored fact from WALCOM's memory by keyword or ID when the user asks you to forget something.",
    params={"query_or_id": {"type": "string", "description": "Memory ID number or phrase to forget"}},
    required=("query_or_id",),
)
def forget_memory(query_or_id: str):
    removed = MEMORY.delete_matching(query_or_id)
    if removed:
        return done(f"Removed {removed} memory item matching '{query_or_id}'.")
    return ask(f"No stored memory matched '{query_or_id}'.")
