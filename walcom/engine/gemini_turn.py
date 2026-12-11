"""Low-Quota Cloud Turn Agent (Gemini 2.5 Flash-Lite / Flash REST + Smart Tool Budget).

When Gemini Live's real-time WebSocket audio quota ('1011 You exceeded your current
quota') is exhausted on a Free-Tier API key, WALCOM seamlessly drops from continuous
WebSocket audio streaming down to:
    Local Whisper STT (0 quota) -> Gemini 2.5 Flash-Lite / Flash REST (18-tool budget) -> Local TTS (0 quota)

This uses Google's separate standard REST quota bucket (~1,000+ free requests/day) and
consumes ~20x fewer tokens per interaction because zero background audio is streamed.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Callable

from google import genai
from google.genai import types

from ..tools.base import Tool
from .ollama_client import CORE_TOOLS, INTENT_BOOSTS, strip_thinking

log = logging.getLogger("walcom.gemini_turn")

TURN_FALLBACK_MODELS = (
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-2.0-flash-lite",
)


def select_gemini_declarations(
    all_tools: dict[str, Tool],
    user_text: str,
    max_tools: int = 22,
) -> list[dict[str, Any]]:
    """Select core + intent-matched Gemini FunctionDeclarations to minimize token usage."""
    import re

    q = user_text.lower()
    chosen: list[str] = [n for n in CORE_TOOLS if n in all_tools]
    for triggers, tool_names in INTENT_BOOSTS:
        if any(trig in q for trig in triggers):
            for tn in tool_names:
                if tn in all_tools and tn not in chosen:
                    chosen.append(tn)

    words = {w for w in re.findall(r"[a-z]{3,}", q)}
    if words and len(chosen) < max_tools:
        scored: list[tuple[int, str]] = []
        for name, t in all_tools.items():
            if name in chosen:
                continue
            hay = (name.replace("_", " ") + " " + t.description).lower()
            hits = sum(1 for w in words if w in hay)
            if hits:
                scored.append((hits, name))
        scored.sort(key=lambda item: -item[0])
        for _hits, name in scored:
            if len(chosen) >= max_tools:
                break
            chosen.append(name)

    return [all_tools[n].declaration() for n in chosen[:max_tools]]


class GeminiTurnAgent:
    """Multi-turn tool-calling agent over standard Gemini REST generate_content."""

    MAX_HISTORY_TURNS = 16
    MAX_TOOL_ROUNDS = 5

    def __init__(
        self,
        api_key_fn: Callable[[], str],
        system_prompt_fn: Callable[[], str],
        tools: dict[str, Tool],
        run_tool_fn: Callable[[str, dict], dict],
    ) -> None:
        self._api_key_fn = api_key_fn
        self._system_prompt_fn = system_prompt_fn
        self._tools = tools
        self._run_tool = run_tool_fn
        self._history: list[types.Content] = []
        self.last_model_used: str = ""

    def clear_history(self) -> None:
        self._history.clear()

    def run_turn(
        self,
        user_text: str,
        on_partial_text: Callable[[str], None] | None = None,
    ) -> str:
        api_key = self._api_key_fn().strip()
        if not api_key:
            raise RuntimeError("No Gemini API key configured.")

        client = genai.Client(api_key=api_key)
        decls = select_gemini_declarations(self._tools, user_text, max_tools=22)
        sys_prompt = self._system_prompt_fn()

        last_err: Exception | None = None
        for model in TURN_FALLBACK_MODELS:
            try:
                reply = self._execute_with_model(
                    client=client,
                    model=model,
                    sys_prompt=sys_prompt,
                    decls=decls,
                    user_text=user_text,
                    on_partial_text=on_partial_text,
                )
                self.last_model_used = model
                return reply
            except Exception as e:
                last_err = e
                msg = str(e).lower()
                log.warning("GeminiTurnAgent failed on %s: %s", model, e)
                if "api_key_invalid" in msg or "api key not valid" in msg or "401" in msg:
                    raise
                continue

        raise RuntimeError(f"All Gemini cloud models hit quota or network limits: {last_err}")

    def _execute_with_model(
        self,
        client: genai.Client,
        model: str,
        sys_prompt: str,
        decls: list[dict[str, Any]],
        user_text: str,
        on_partial_text: Callable[[str], None] | None,
    ) -> str:
        working: list[types.Content] = [
            *self._history[-self.MAX_HISTORY_TURNS :],
            types.Content(role="user", parts=[types.Part.from_text(text=user_text)]),
        ]
        seen_calls: dict[str, dict] = {}

        for round_idx in range(self.MAX_TOOL_ROUNDS + 1):
            allow_tools = round_idx < self.MAX_TOOL_ROUNDS and bool(decls)
            cfg = types.GenerateContentConfig(
                system_instruction=sys_prompt,
                temperature=0.2,
                tools=[{"function_declarations": decls}] if allow_tools else None,
            )
            resp = client.models.generate_content(model=model, contents=working, config=cfg)

            cand = resp.candidates[0] if resp.candidates else None
            model_content = cand.content if (cand and cand.content) else None
            calls = list(resp.function_calls or [])

            if not calls:
                raw_txt = strip_thinking(resp.text or "") or "Done."
                working.append(
                    model_content
                    or types.Content(role="model", parts=[types.Part.from_text(text=raw_txt)])
                )
                self._history = working[-self.MAX_HISTORY_TURNS :]
                if on_partial_text:
                    on_partial_text(raw_txt)
                return raw_txt

            if model_content is not None:
                working.append(model_content)

            fn_parts: list[types.Part] = []
            for fc in calls:
                t_name = fc.name or ""
                t_args = dict(fc.args) if fc.args else {}
                sig = f"{t_name}:{json.dumps(t_args, sort_keys=True)}"
                if sig in seen_calls:
                    out = dict(seen_calls[sig])
                    out["note"] = "Already executed in this turn; summarize outcome to user now."
                else:
                    out = self._run_tool(t_name, t_args)
                    seen_calls[sig] = out
                fn_parts.append(types.Part.from_function_response(name=t_name, response=out))

            working.append(types.Content(role="user", parts=fn_parts))

        return "Done."
