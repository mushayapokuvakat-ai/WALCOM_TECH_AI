"""The safety gate — the ONLY path from the model to a tool.

  * Unknown tools and bad arguments are refused, never guessed at.
  * SENSITIVE and CRITICAL tools wait for the USER (a spoken answer that the
    app — not the model — checks, or a click). The model can never confirm
    its own action.
  * Every call, confirmed or not, is appended to the audit log.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Protocol

from . import paths
from .tools.base import REGISTRY, Result, Risk, coerce_args, failed

log = logging.getLogger("walcom.safety")


class Confirmer(Protocol):
    def __call__(self, prompt: str, risk: Risk) -> bool: ...


def _deny_all(prompt: str, risk: Risk) -> bool:
    return False


class Gate:
    def __init__(self, confirmer: Confirmer = _deny_all,
                 on_event: Callable[[str, dict, dict], None] | None = None):
        self.confirmer = confirmer
        self.on_event = on_event
        self._audit_lock = threading.Lock()

    def run(self, name: str, args: dict | None) -> dict:
        t0 = time.time()
        t = REGISTRY.get(name)
        if t is None:
            res = failed(f"There is no tool called '{name}'.")
            self._audit(name, args or {}, res, t0, confirmed=None)
            return res.to_dict()

        clean = coerce_args(t, args or {})
        missing = [r for r in t.required if clean.get(r) in (None, "")]
        if missing:
            res = Result("ask", f"Missing {', '.join(missing)} — ask the user for it.")
            self._audit(name, clean, res, t0, confirmed=None)
            return res.to_dict()

        confirmed: bool | None = None
        if t.risk >= Risk.CRITICAL:
            from .settings import Settings

            if Settings.load().policy_lock_critical:
                res = failed(
                    f"'{name}' is locked by the active Policy Profile (Care/School safety lock)."
                )
                self._audit(name, clean, res, t0, confirmed=False)
                return res.to_dict()

        if t.risk > Risk.SAFE:
            prompt = t.confirmation_text(clean)
            try:
                confirmed = bool(self.confirmer(prompt, t.risk))
            except Exception:
                log.exception("confirmer crashed")
                confirmed = False
            if not confirmed:
                res = failed("The user did not confirm, so nothing was done.")
                self._audit(name, clean, res, t0, confirmed=False)
                return res.to_dict()

        try:
            res = t.func(**clean)
            if not isinstance(res, Result):
                res = Result("unverified", str(res))
        except Exception as e:  # a tool bug must never kill the session
            log.exception("tool %s crashed", name)
            res = failed(f"{name} hit an internal error: {e}")
        self._audit(name, clean, res, t0, confirmed)
        return res.to_dict()

    def _audit(self, name: str, args: dict, res: Result, t0: float, confirmed: bool | None) -> None:
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t0)),
            "tool": name, "args": args, "status": res.status, "message": res.message,
            "confirmed": confirmed, "ms": int((time.time() - t0) * 1000),
        }
        try:
            with self._audit_lock, open(paths.audit_file(), "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        except Exception:
            log.exception("audit write failed")
        if self.on_event:
            try:
                self.on_event(name, args, res.to_dict())
            except Exception:
                pass


# ── spoken confirmation matching ──────────────────────────────────────────
CODE_WORDS = ["orange", "purple", "silver", "rocket", "garden", "tiger", "violet", "window"]
_YES = ("yes", "yeah", "yep", "confirm", "do it", "go ahead", "sure", "okay", "ok", "proceed")
_NO = ("no", "nope", "cancel", "stop", "don't", "do not", "abort", "never mind", "nevermind")


def _words(text: str) -> list[str]:
    import re
    return re.findall(r"[a-z']+", text.lower())


def judge_spoken(text: str, risk: Risk, code: str) -> bool | None:
    """True = approved, False = refused, None = not an answer (keep waiting)."""
    w = _words(text)
    joined = " ".join(w)
    if any((" " + n + " ") in (" " + joined + " ") for n in _NO):
        return False
    if risk >= Risk.CRITICAL:
        return True if ("confirm" in w and code in w) else None
    if any((" " + y + " ") in (" " + joined + " ") for y in _YES):
        return True
    return None


@dataclass
class ConfirmRequest:
    prompt: str
    risk: Risk
    code: str
    heard: str = ""
    answer: bool | None = None
    event: threading.Event = field(default_factory=threading.Event)

    @property
    def spoken_phrase(self) -> str:
        return f"confirm {self.code}" if self.risk >= Risk.CRITICAL else "yes"

    def resolve(self, value: bool) -> None:
        if self.answer is None:
            self.answer = value
            self.event.set()

    def hear(self, text: str) -> None:
        self.heard += " " + text
        verdict = judge_spoken(self.heard, self.risk, self.code)
        if verdict is not None:
            self.resolve(verdict)
