"""The tool framework.

A tool is a plain Python function decorated with @tool. The decorator records
its description, its parameters (as a small JSON-schema dict) and its risk
level. The registry turns that into Gemini function declarations, and the
safety gate (vox.safety) is the only thing that ever calls a tool.

Every tool returns a Result. The status is a promise about what was CHECKED:

    done        it happened and was verified
    unverified  the request went out but the result could not be confirmed
    failed      it did not happen (message says why)
    ask         nothing was done because doing it would have been a guess
"""
from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any, Callable


class Risk(enum.IntEnum):
    SAFE = 0        # runs immediately
    SENSITIVE = 1   # needs a yes (spoken or clicked)
    CRITICAL = 2    # needs a spoken code word or a click


@dataclass
class Result:
    status: str
    message: str
    data: Any = None

    def to_dict(self) -> dict:
        d = {"status": self.status, "message": self.message}
        if self.data is not None:
            d["data"] = self.data
        return d


def done(msg: str, data: Any = None) -> Result:
    return Result("done", msg, data)


def unverified(msg: str, data: Any = None) -> Result:
    return Result("unverified", msg, data)


def failed(msg: str, data: Any = None) -> Result:
    return Result("failed", msg, data)


def ask(msg: str, data: Any = None) -> Result:
    return Result("ask", msg, data)


@dataclass
class Tool:
    name: str
    description: str
    func: Callable[..., Result]
    params: dict[str, dict] = field(default_factory=dict)
    required: tuple[str, ...] = ()
    risk: Risk = Risk.SAFE
    # Builds the sentence shown/spoken when confirmation is needed.
    confirm: Callable[[dict], str] | None = None

    def confirmation_text(self, args: dict) -> str:
        if self.confirm:
            try:
                return self.confirm(args)
            except Exception:
                pass
        return f"Run {self.name.replace('_', ' ')}?"

    def declaration(self) -> dict:
        """Gemini FunctionDeclaration as a dict."""
        decl: dict[str, Any] = {"name": self.name, "description": self.description}
        if self.params:
            decl["parameters"] = {
                "type": "OBJECT",
                "properties": {k: _schema(v) for k, v in self.params.items()},
                "required": list(self.required),
            }
        return decl


_TYPE_MAP = {"string": "STRING", "integer": "INTEGER", "number": "NUMBER",
             "boolean": "BOOLEAN", "array": "ARRAY", "object": "OBJECT"}


def _schema(p: dict) -> dict:
    out = dict(p)
    out["type"] = _TYPE_MAP.get(str(p.get("type", "string")).lower(), "STRING")
    if "items" in out:
        out["items"] = _schema(out["items"])
    return out


REGISTRY: dict[str, Tool] = {}


def tool(name: str, description: str, params: dict[str, dict] | None = None,
         required: tuple[str, ...] | list[str] = (), risk: Risk = Risk.SAFE,
         confirm: Callable[[dict], str] | None = None):
    def wrap(func: Callable[..., Result]) -> Callable[..., Result]:
        if name in REGISTRY:
            raise ValueError(f"duplicate tool name: {name}")
        REGISTRY[name] = Tool(name, description, func, params or {}, tuple(required), risk, confirm)
        return func
    return wrap


def coerce_args(t: Tool, args: dict) -> dict:
    """Drop unknown arguments and coerce simple types (models send '40' for 40)."""
    out: dict[str, Any] = {}
    for k, v in (args or {}).items():
        spec = t.params.get(k)
        if spec is None:
            continue
        typ = str(spec.get("type", "string")).lower()
        try:
            if typ == "integer" and not isinstance(v, bool):
                v = int(round(float(str(v).strip().rstrip("%"))))
            elif typ == "number":
                v = float(str(v).strip().rstrip("%"))
            elif typ == "boolean" and isinstance(v, str):
                v = v.strip().lower() in ("true", "yes", "1", "on")
            elif typ == "string" and not isinstance(v, str):
                v = str(v)
        except (TypeError, ValueError):
            pass
        out[k] = v
    return out


def load_all_tools() -> dict[str, Tool]:
    """Import every tool module so their @tool decorators register."""
    from .. import briefing, dictation  # noqa: F401
    from . import (  # noqa: F401
        apps,
        browser_media,
        comms,
        email_tools,
        enterprise,
        files,
        grid,
        keyboard,
        media,
        memory_tools,
        os_settings,
        research_tools,
        routines_tools,
        system,
        tutor_tools,
        uia,
        verticals,
        vision,
        weather,
        web,
        windows,
    )
    from ..plugins import PLUGINS

    PLUGINS.load_all()
    return REGISTRY
