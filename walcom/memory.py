"""DPAPI-encrypted SQLite memory store for WALCOM.

Every stored fact is encrypted at rest using Windows DPAPI (walcom.secrets), so
copying memory.sqlite3 to another machine or account reveals zero plaintext.
Provides prompt-budgeted context injection plus full search and one-click deletion
for POPIA / GDPR user control.
"""
from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import dataclass

from . import paths, secrets

CATEGORIES = ("preference", "person", "location", "project", "work", "health", "general")


def _db_path():
    return paths.data_dir() / "memory.sqlite3"


@dataclass
class MemoryItem:
    id: int
    category: str
    fact: str
    created_at: str
    updated_at: str


class MemoryStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(_db_path()), timeout=10.0)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT NOT NULL,
                ciphertext TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        return conn

    def add(self, fact: str, category: str = "general") -> MemoryItem:
        clean_fact = " ".join(fact.strip().split())
        if not clean_fact:
            raise ValueError("Empty fact")
        cat = category.strip().lower() if category else "general"
        if cat not in CATEGORIES:
            cat = "general"

        now = time.strftime("%Y-%m-%d %H:%M")
        with self._lock:
            # Check for exact case-insensitive duplicate so we update timestamp instead of duplicating
            existing = self.list_all()
            for item in existing:
                if item.fact.lower() == clean_fact.lower():
                    token = secrets.protect(clean_fact)
                    with self._connect() as conn:
                        conn.execute(
                            "UPDATE memories SET category = ?, ciphertext = ?, updated_at = ? WHERE id = ?",
                            (cat, token, now, item.id),
                        )
                    return MemoryItem(item.id, cat, clean_fact, item.created_at, now)

            token = secrets.protect(clean_fact)
            with self._connect() as conn:
                cur = conn.execute(
                    "INSERT INTO memories (category, ciphertext, created_at, updated_at) VALUES (?, ?, ?, ?)",
                    (cat, token, now, now),
                )
                row_id = int(cur.lastrowid or 0)
            return MemoryItem(row_id, cat, clean_fact, now, now)

    def list_all(self) -> list[MemoryItem]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, category, ciphertext, created_at, updated_at FROM memories ORDER BY updated_at DESC, id DESC"
            ).fetchall()
        out: list[MemoryItem] = []
        for row_id, cat, cipher, created, updated in rows:
            plain = secrets.unprotect(cipher)
            if plain:
                out.append(MemoryItem(int(row_id), str(cat), plain, str(created), str(updated)))
        return out

    def search(self, query: str = "", limit: int = 25) -> list[MemoryItem]:
        items = self.list_all()
        q = query.strip().lower()
        if not q:
            return items[:limit]
        tokens = [t for t in q.split() if t]
        scored: list[tuple[int, MemoryItem]] = []
        for it in items:
            hay = f"{it.category} {it.fact}".lower()
            hits = sum(2 if tok in it.fact.lower() else 1 for tok in tokens if tok in hay)
            if q in hay:
                hits += 3
            if hits > 0:
                scored.append((hits, it))
        scored.sort(key=lambda pair: (-pair[0], -pair[1].id))
        return [it for _s, it in scored[:limit]]

    def delete_by_id(self, memory_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM memories WHERE id = ?", (int(memory_id),))
            return (cur.rowcount or 0) > 0

    def delete_matching(self, query_or_id: str) -> int:
        raw = query_or_id.strip()
        if not raw:
            return 0
        if raw.isdigit():
            return 1 if self.delete_by_id(int(raw)) else 0
        matches = self.search(raw, limit=5)
        if not matches:
            return 0
        # Delete the closest matching fact
        return 1 if self.delete_by_id(matches[0].id) else 0

    def clear_all(self) -> int:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM memories")
            return int(cur.rowcount or 0)

    def prompt_summary(self, max_chars: int = 1600) -> str:
        items = self.list_all()
        if not items:
            return ""
        lines: list[str] = []
        used = 0
        omitted = 0
        for it in items:
            line = f"- [{it.category}] {it.fact}"
            if used + len(line) + 2 > max_chars:
                omitted += 1
                continue
            lines.append(line)
            used += len(line) + 1
        header = "KNOWN USER FACTS & PREFERENCES (encrypted local memory):\n" + "\n".join(lines)
        if omitted:
            header += f"\n({omitted} older fact(s) omitted from summary — call recall_memories to search all.)"
        return header


MEMORY = MemoryStore()
