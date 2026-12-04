"""Unified Routines, Smart Reminders & Quiet Hours engine for WALCOM.

Handles one-time reminders ('in 15 minutes', 'tomorrow at 09:00'), daily/weekly
schedules ('every weekday at 08:30'), repeating intervals ('every 60 minutes'),
and quiet hours (holding back unprompted interval routines while letting explicit
one-shot reminders ring at the exact time chosen).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from . import paths

log = logging.getLogger("walcom.routines")

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _routines_file():
    return paths.data_dir() / "routines.json"


@dataclass
class QuietHours:
    enabled: bool = True
    start: str = "23:00"
    end: str = "07:00"

    def is_quiet_now(self, now: dt.datetime | None = None) -> bool:
        if not self.enabled:
            return False
        now = now or dt.datetime.now()
        cur = now.hour * 60 + now.minute
        sh, sm = _parse_hhmm(self.start)
        eh, em = _parse_hhmm(self.end)
        s_min, e_min = sh * 60 + sm, eh * 60 + em
        if s_min <= e_min:
            return s_min <= cur < e_min
        return cur >= s_min or cur < e_min


def _parse_hhmm(s: str) -> tuple[int, int]:
    parts = s.strip().split(":")
    h = max(0, min(23, int(parts[0])))
    m = max(0, min(59, int(parts[1]) if len(parts) > 1 else 0))
    return h, m


@dataclass
class Routine:
    id: str
    name: str
    schedule_kind: str              # once | daily | weekly | interval
    action_kind: str                # say | do | research
    payload: str                    # message to say, instruction to do, or research topic
    enabled: bool = True
    at_iso: str = ""                # for 'once': YYYY-MM-DDTHH:MM
    time_hhmm: str = "08:30"        # for 'daily' / 'weekly'
    days: list[str] = field(default_factory=list)  # ['mon','tue',...] for 'weekly'
    interval_minutes: int = 60      # for 'interval'
    next_run_ts: float = 0.0
    last_run_iso: str = ""
    respect_quiet_hours: bool = True

    def compute_next_run(self, after: dt.datetime | None = None) -> float:
        now = after or dt.datetime.now()
        if self.schedule_kind == "once":
            try:
                target = dt.datetime.fromisoformat(self.at_iso)
                return target.timestamp()
            except ValueError:
                return 0.0

        if self.schedule_kind == "interval":
            mins = max(5, int(self.interval_minutes or 60))
            return (now + dt.timedelta(minutes=mins)).timestamp()

        h, m = _parse_hhmm(self.time_hhmm or "08:30")
        candidate = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if self.schedule_kind == "daily":
            if candidate <= now:
                candidate += dt.timedelta(days=1)
            return candidate.timestamp()

        if self.schedule_kind == "weekly":
            valid_days = {WEEKDAYS.index(d[:3].lower()) for d in self.days if d[:3].lower() in WEEKDAYS}
            if not valid_days:
                valid_days = set(range(5))  # default Mon-Fri
            for offset in range(8):
                cand = candidate + dt.timedelta(days=offset)
                if cand.weekday() in valid_days and cand > now:
                    return cand.timestamp()
        return (now + dt.timedelta(days=1)).timestamp()


class RoutineManager:
    # Grace window if PC was off/asleep when a reminder fell due
    LATE_GRACE_SECONDS = 7200.0

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._on_fire: Callable[[Routine], None] | None = None
        self._on_change: Callable[[], None] | None = None

    def set_handlers(
        self,
        on_fire: Callable[[Routine], None] | None = None,
        on_change: Callable[[], None] | None = None,
    ) -> None:
        self._on_fire = on_fire
        self._on_change = on_change

    # ── persistence ───────────────────────────────────────────────────────
    def _load_state(self) -> tuple[QuietHours, list[Routine]]:
        f = _routines_file()
        if not f.exists():
            # Seed a ready-to-enable Morning Briefing routine (off by default)
            brief = Routine(
                id="morning-briefing",
                name="Morning Briefing",
                schedule_kind="daily",
                action_kind="do",
                payload="Give me a concise morning briefing: current time, today's weather, and upcoming agenda.",
                enabled=False,
                time_hhmm="08:00",
                respect_quiet_hours=True,
            )
            brief.next_run_ts = brief.compute_next_run()
            qh = QuietHours()
            self._save_state(qh, [brief])
            return qh, [brief]
        try:
            raw = json.loads(f.read_text(encoding="utf-8"))
            qh = QuietHours(**(raw.get("quiet_hours") or {}))
            routines = [Routine(**r) for r in (raw.get("routines") or []) if isinstance(r, dict)]
            return qh, routines
        except Exception:
            return QuietHours(), []

    def _save_state(self, qh: QuietHours, routines: list[Routine]) -> None:
        f = _routines_file()
        tmp = f.with_suffix(".tmp")
        data = {
            "quiet_hours": asdict(qh),
            "routines": [asdict(r) for r in routines],
        }
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, f)

    def _notify_changed(self) -> None:
        if self._on_change:
            try:
                self._on_change()
            except Exception:
                pass

    # ── CRUD ──────────────────────────────────────────────────────────────
    def list_all(self) -> tuple[QuietHours, list[Routine]]:
        with self._lock:
            return self._load_state()

    def set_quiet_hours(self, enabled: bool, start: str = "23:00", end: str = "07:00") -> QuietHours:
        _parse_hhmm(start)
        _parse_hhmm(end)
        with self._lock:
            _old_qh, routines = self._load_state()
            qh = QuietHours(enabled=bool(enabled), start=start, end=end)
            self._save_state(qh, routines)
        self._notify_changed()
        return qh

    def add_reminder_in(self, minutes: float, message: str) -> Routine:
        target = dt.datetime.now() + dt.timedelta(minutes=max(0.1, float(minutes)))
        return self.add_routine(
            name=f"Reminder: {message[:40]}",
            schedule_kind="once",
            action_kind="say",
            payload=message,
            at_iso=target.isoformat(timespec="seconds"),
            respect_quiet_hours=False,  # explicit reminder chosen by user always rings
        )

    def add_routine(
        self,
        name: str,
        schedule_kind: str,
        action_kind: str,
        payload: str,
        at_iso: str = "",
        time_hhmm: str = "08:30",
        days: list[str] | None = None,
        interval_minutes: int = 60,
        respect_quiet_hours: bool = True,
    ) -> Routine:
        sk = schedule_kind.strip().lower()
        ak = action_kind.strip().lower()
        if sk not in ("once", "daily", "weekly", "interval"):
            raise ValueError(f"Unsupported schedule_kind '{schedule_kind}'")
        if ak not in ("say", "do", "research"):
            raise ValueError(f"Unsupported action_kind '{action_kind}'")

        r = Routine(
            id=uuid.uuid4().hex[:8],
            name=name.strip() or payload[:36],
            schedule_kind=sk,
            action_kind=ak,
            payload=payload.strip(),
            enabled=True,
            at_iso=at_iso,
            time_hhmm=time_hhmm,
            days=[d.strip().lower()[:3] for d in (days or [])],
            interval_minutes=max(5, int(interval_minutes or 60)),
            respect_quiet_hours=(False if sk == "once" else bool(respect_quiet_hours)),
        )
        r.next_run_ts = r.compute_next_run()
        with self._lock:
            qh, routines = self._load_state()
            routines.append(r)
            self._save_state(qh, routines)
        self._notify_changed()
        return r

    def set_enabled(self, routine_id_or_name: str, enabled: bool) -> Routine | None:
        key = routine_id_or_name.strip().lower()
        with self._lock:
            qh, routines = self._load_state()
            target = next(
                (r for r in routines if r.id.lower() == key or key in r.name.lower()),
                None,
            )
            if target is None:
                return None
            target.enabled = bool(enabled)
            if target.enabled:
                target.next_run_ts = target.compute_next_run()
            self._save_state(qh, routines)
        self._notify_changed()
        return target

    def delete(self, routine_id_or_name: str) -> bool:
        key = routine_id_or_name.strip().lower()
        with self._lock:
            qh, routines = self._load_state()
            kept = [r for r in routines if r.id.lower() != key and key not in r.name.lower()]
            if len(kept) == len(routines):
                return False
            self._save_state(qh, kept)
        self._notify_changed()
        return True

    # ── scheduler tick & daemon ───────────────────────────────────────────
    def tick(self, now: dt.datetime | None = None) -> list[Routine]:
        """Evaluate due routines at `now`, advance schedules, and fire callbacks."""
        now_dt = now or dt.datetime.now()
        now_ts = now_dt.timestamp()
        fired: list[Routine] = []

        with self._lock:
            qh, routines = self._load_state()
            dirty = False
            quiet = qh.is_quiet_now(now_dt)

            for r in routines:
                if not r.enabled or r.next_run_ts <= 0:
                    continue
                if now_ts < r.next_run_ts:
                    continue

                lateness = now_ts - r.next_run_ts
                # Suppress unprompted routines during Quiet Hours (reschedule cleanly)
                if quiet and r.respect_quiet_hours and r.schedule_kind != "once":
                    r.next_run_ts = r.compute_next_run(now_dt)
                    dirty = True
                    continue

                if lateness <= self.LATE_GRACE_SECONDS:
                    fired.append(Routine(**asdict(r)))
                    r.last_run_iso = now_dt.isoformat(timespec="seconds")

                if r.schedule_kind == "once":
                    r.enabled = False
                    r.next_run_ts = 0.0
                else:
                    r.next_run_ts = r.compute_next_run(now_dt)
                dirty = True

            if dirty:
                self._save_state(qh, routines)

        if dirty:
            self._notify_changed()
        for item in fired:
            if self._on_fire:
                try:
                    self._on_fire(item)
                except Exception:
                    log.exception("routine fire handler failed for %s", item.name)
        return fired

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="walcom-routines", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                log.exception("routine tick crashed")
            self._stop.wait(timeout=5.0)


ROUTINES = RoutineManager()
