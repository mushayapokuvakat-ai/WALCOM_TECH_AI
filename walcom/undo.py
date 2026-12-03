"""Reversible action ledger for WALCOM.

Records file moves/renames, creations, overwrites, soft-deletes, and Windows
registry toggles so saying "undo that" reverses the last change cleanly and
verifies the restoration.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from . import paths

MAX_ENTRIES = 50


def _ledger_file() -> Path:
    return paths.data_dir() / "undo_ledger.json"


def backup_dir() -> Path:
    d = paths.data_dir() / "undo_backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def trash_dir() -> Path:
    d = paths.data_dir() / "trash"
    d.mkdir(parents=True, exist_ok=True)
    return d


@dataclass
class UndoEntry:
    id: str
    ts: str
    kind: str           # move | created | overwrite | trash | registry_dword
    summary: str
    payload: dict[str, Any]


class UndoLedger:
    def __init__(self) -> None:
        self._lock = threading.Lock()

    def _load(self) -> list[UndoEntry]:
        f = _ledger_file()
        if not f.exists():
            return []
        try:
            raw = json.loads(f.read_text(encoding="utf-8"))
            return [UndoEntry(**item) for item in raw if isinstance(item, dict)]
        except Exception:
            return []

    def _save(self, entries: list[UndoEntry]) -> None:
        entries = entries[-MAX_ENTRIES:]
        f = _ledger_file()
        tmp = f.with_suffix(".tmp")
        tmp.write_text(
            json.dumps([asdict(e) for e in entries], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(tmp, f)

    def record(self, kind: str, summary: str, payload: dict[str, Any]) -> str:
        with self._lock:
            entries = self._load()
            eid = uuid.uuid4().hex[:10]
            entries.append(
                UndoEntry(
                    id=eid,
                    ts=time.strftime("%Y-%m-%dT%H:%M:%S"),
                    kind=kind,
                    summary=summary,
                    payload=payload,
                )
            )
            self._save(entries)
            return eid

    def list_recent(self, limit: int = 10) -> list[dict[str, str]]:
        with self._lock:
            entries = self._load()
        return [
            {"id": e.id, "time": e.ts, "kind": e.kind, "summary": e.summary}
            for e in reversed(entries[-limit:])
        ]

    def undo_last(self) -> tuple[bool, str]:
        with self._lock:
            entries = self._load()
            if not entries:
                return False, "There is nothing in the undo history to reverse."
            entry = entries.pop()
            self._save(entries)

        try:
            msg = self._apply_reverse(entry)
            return True, msg
        except Exception as e:
            # Re-push if undo failed so the user doesn't lose the record
            with self._lock:
                cur = self._load()
                cur.append(entry)
                self._save(cur)
            return False, f"Couldn't undo '{entry.summary}': {e}"

    def _apply_reverse(self, entry: UndoEntry) -> str:
        p = entry.payload
        if entry.kind == "move":
            src = Path(p["src"])
            dst = Path(p["dst"])
            if not dst.exists():
                raise FileNotFoundError(f"{dst} is no longer there")
            if src.exists():
                raise FileExistsError(f"{src} already exists")
            src.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(dst), str(src))
            return f"Moved '{dst.name}' back to {src}."

        if entry.kind == "created":
            target = Path(p["path"])
            if not target.exists():
                return f"'{target.name}' was already gone."
            staged = trash_dir() / f"undone_{entry.id}_{target.name}"
            shutil.move(str(target), str(staged))
            return f"Removed newly created '{target.name}' (kept safely in WALCOM trash)."

        if entry.kind == "overwrite":
            target = Path(p["path"])
            backup = Path(p["backup"])
            if not backup.exists():
                raise FileNotFoundError("Backup copy is missing")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(backup), str(target))
            backup.unlink(missing_ok=True)
            return f"Restored previous contents of '{target.name}'."

        if entry.kind == "trash":
            orig = Path(p["original"])
            trashed = Path(p["trashed"])
            if not trashed.exists():
                raise FileNotFoundError("Trashed item is no longer in WALCOM trash")
            if orig.exists():
                raise FileExistsError(f"{orig} already exists")
            orig.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(trashed), str(orig))
            return f"Restored '{orig.name}' back to {orig.parent}."

        if entry.kind == "registry_dword":
            import winreg

            hive = winreg.HKEY_CURRENT_USER
            with winreg.CreateKey(hive, p["subkey"]) as k:
                for name, val in p["values"].items():
                    winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, int(val))
            return f"Restored setting: {entry.summary}."

        raise ValueError(f"Unknown undo kind '{entry.kind}'")


LEDGER = UndoLedger()
