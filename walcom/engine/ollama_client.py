"""OpenAI-compatible local/offline LLM client (Ollama, LM Studio, llama.cpp, vLLM).

Tuned specifically for CPU-only 16 GB RAM machines:
  * Normalizes localhost -> 127.0.0.1 and bypasses system proxies for local/LAN hosts.
  * Applies a dynamic Smart Tool Budget (~16 tools per turn instead of all 53) so a
    3B–4B CPU model evaluates prompts in ~1–2 s instead of 12+ s.
  * Strips <think>...</think> reasoning blocks before speech synthesis.
  * Guards against repeated identical tool calls and runaway tool loops.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import re
import time
import urllib.parse
from dataclasses import dataclass
from typing import Any, Callable

import httpx

from ..tools.base import Tool

log = logging.getLogger("walcom.ollama")

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434/v1"
# ~1.9 GB Q4_K_M — ideal balance of speed (~20 tok/s on 8-core CPU) and reliable tool calling on 16 GB RAM.
RECOMMENDED_CPU_MODEL = "qwen2.5:3b"

CORE_TOOLS = (
    "open_app",
    "close_app",
    "switch_to_app",
    "window_control",
    "type_text",
    "press_keys",
    "set_volume",
    "change_volume",
    "get_datetime",
    "undo_last_action",
)

# Intent keywords that pull specialized tools into the turn's budget on demand.
INTENT_BOOSTS: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (
        ("click", "button", "link", "tab", "menu", "checkbox", "field", "box", "input", "element", "thumbnail", "select"),
        ("click_element", "click_on_screen", "set_element_text", "inspect_window_elements", "mouse_action"),
    ),
    (
        ("youtube", "video", "song", "music", "track", "stream", "watch"),
        ("play_youtube", "select_youtube_result", "media_control"),
    ),
    (
        ("teach", "tutor", "study", "syllabus", "topic", "lecture", "quiz", "exam", "revision", "notes", "pdf", "slides", "pptx"),
        ("start_document_tutor", "advance_study_topic", "get_study_progress", "stop_document_tutor",
         "generate_study_quiz", "export_study_notes_docx"),
    ),
    (
        ("email", "emails", "inbox", "unread", "reply", "forward", "draft", "mail", "send"),
        ("read_user_emails", "compile_email_response", "edit_compiled_email_draft", "send_compiled_email_draft",
         "compose_email", "read_outlook_inbox"),
    ),
    (
        ("news", "briefing", "zimbabwe", "education", "agriculture", "finance", "technology", "mining", "headlines"),
        ("get_sector_news_briefing",),
    ),
    (
        ("word", "docx", "minutes", "excel", "xlsx", "csv", "spreadsheet", "sop", "manual", "policy", "handbook"),
        ("write_word_document", "create_meeting_minutes", "analyze_spreadsheet", "ask_company_knowledge_base"),
    ),
    (
        ("grid", "cell", "number", "zoom", "mouse", "cursor", "scroll", "drag", "right click", "double click"),
        ("show_mouse_grid", "zoom_mouse_grid", "click_mouse_grid", "hide_mouse_grid", "mouse_action"),
    ),
    (
        ("file", "folder", "directory", "desktop", "download", "downloads", "document", "documents",
         "rename", "move", "copy", "delete", "trash", "read", "write", "save", "create", "search"),
        ("list_files", "search_files", "read_text_file", "write_text_file", "create_folder",
         "move_or_rename_file", "copy_file", "delete_file", "open_file_or_folder"),
    ),
    (
        ("wifi", "wi-fi", "wireless", "internet", "network", "bluetooth", "dark", "light", "theme",
         "setting", "settings", "clipboard", "paste", "copied"),
        ("get_wireless_status", "enable_wireless", "disable_wireless", "set_windows_theme",
         "open_windows_setting", "read_clipboard", "write_clipboard"),
    ),
    (
        ("mute", "unmute", "sound", "speaker", "bright", "brightness", "dim", "music", "song",
         "play", "pause", "skip", "next", "previous"),
        ("mute", "get_volume", "set_brightness", "change_brightness", "media_control"),
    ),
    (
        ("battery", "cpu", "ram", "memory", "status", "lock", "sleep", "shutdown", "shut down",
         "restart", "reboot", "sign out", "cancel"),
        ("system_status", "lock_pc", "sleep_pc", "shutdown_pc", "restart_pc", "sign_out", "cancel_shutdown"),
    ),
    (
        ("web", "website", "url", "browser", "google", "youtube", "wikipedia", "maps"),
        ("open_website", "search_web_in_browser"),
    ),
    (
        ("dictate", "dictation"),
        ("set_dictation_mode",),
    ),
    (
        ("remember", "memory", "forget", "my name", "live in", "city", "prefer"),
        ("remember_fact", "recall_memories", "forget_memory"),
    ),
    (
        ("remind", "reminder", "routine", "every day", "morning", "briefing", "quiet hours"),
        ("set_reminder", "create_routine", "list_routines", "toggle_routine", "delete_routine", "set_quiet_hours"),
    ),
    (
        ("weather", "temperature", "rain", "forecast"),
        ("get_weather",),
    ),
    (
        ("calendar", "agenda", "schedule", "appointment", "meeting", "event", "email", "mail", "inbox", "whatsapp", "message"),
        ("add_calendar_event", "list_upcoming_events", "delete_calendar_event", "compose_email",
         "read_outlook_inbox", "open_whatsapp_chat", "send_whatsapp_message"),
    ),
    (
        ("research", "report", "investigate", "compare"),
        ("start_deep_research", "get_research_status", "cancel_research_task"),
    ),
    (
        ("scam", "phishing", "suspicious", "fraud", "wellness", "check in", "read window", "screen reader"),
        ("check_for_scam", "log_wellness_checkin", "read_active_window", "set_speech_speed"),
    ),
    (
        ("client", "crm", "lead", "followup", "follow up", "invoice", "quote", "roi", "hours saved", "pack", "language"),
        ("add_client_contact", "log_client_note", "list_client_followups", "generate_invoice",
         "get_roi_summary", "switch_vertical_pack", "set_language_preference"),
    ),
]


def normalize_base_url(url: str) -> tuple[str, bool]:
    """Return (clean_v1_base_url, is_local_or_lan)."""
    raw = (url or DEFAULT_OLLAMA_URL).strip().rstrip("/")
    if "://" not in raw:
        raw = "http://" + raw
    parsed = urllib.parse.urlparse(raw)
    host = (parsed.hostname or "127.0.0.1").lower()
    is_local = host in ("localhost", "127.0.0.1", "::1")
    if not is_local:
        try:
            ip = ipaddress.ip_address(host)
            is_local = ip.is_private or ip.is_loopback
        except ValueError:
            is_local = host.endswith(".local")

    # Replace 'localhost' with 127.0.0.1 on Windows so IPv6 ::1 never fails to connect
    netloc = parsed.netloc
    if host == "localhost":
        netloc = f"127.0.0.1:{parsed.port}" if parsed.port else "127.0.0.1"
    path = parsed.path.rstrip("/")
    if not path:
        path = "/v1"
    rebuilt = urllib.parse.urlunparse((parsed.scheme, netloc, path, "", "", ""))
    return rebuilt, is_local


def strip_thinking(text: str) -> str:
    """Remove <think>...</think> blocks (complete or trailing unclosed) from reasoning models."""
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    # If an unclosed <think> is still open mid-stream, hide everything from <think> onward
    idx = cleaned.lower().find("<think>")
    if idx != -1:
        cleaned = cleaned[:idx]
    return cleaned.strip()


def select_tools_for_turn(
    all_tools: dict[str, Tool],
    user_text: str,
    max_tools: int = 18,
) -> list[dict[str, Any]]:
    """Pick the core tools + intent-matched tools within max_tools and convert to OpenAI format."""
    q = user_text.lower()
    chosen_names: list[str] = [n for n in CORE_TOOLS if n in all_tools]

    # 1. Explicit intent group boosts
    for triggers, tool_names in INTENT_BOOSTS:
        if any(trig in q for trig in triggers):
            for tn in tool_names:
                if tn in all_tools and tn not in chosen_names:
                    chosen_names.append(tn)

    # 2. Keyword overlap fallback against remaining tools
    words = {w for w in re.findall(r"[a-z]{3,}", q)}
    if words and len(chosen_names) < max_tools:
        scored: list[tuple[int, str]] = []
        for name, t in all_tools.items():
            if name in chosen_names or name == "describe_screen":
                continue  # text-only offline mode skips cloud screen vision
            hay = (name.replace("_", " ") + " " + t.description).lower()
            hits = sum(1 for w in words if w in hay)
            if hits:
                scored.append((hits, name))
        scored.sort(key=lambda item: -item[0])
        for _hits, name in scored:
            if len(chosen_names) >= max_tools:
                break
            chosen_names.append(name)

    chosen_names = chosen_names[:max_tools]
    return [_to_openai_tool(all_tools[n]) for n in chosen_names]


def _lower_schema(spec: dict[str, Any]) -> dict[str, Any]:
    out = dict(spec)
    if "type" in out:
        out["type"] = str(out["type"]).lower()
    if "properties" in out:
        out["properties"] = {k: _lower_schema(v) for k, v in out["properties"].items()}
    if "items" in out:
        out["items"] = _lower_schema(out["items"])
    return out


def _to_openai_tool(t: Tool) -> dict[str, Any]:
    params: dict[str, Any] = {"type": "object", "properties": {}}
    if t.params:
        params["properties"] = {k: _lower_schema(v) for k, v in t.params.items()}
        if t.required:
            params["required"] = list(t.required)
    return {
        "type": "function",
        "function": {
            "name": t.name,
            "description": t.description,
            "parameters": params,
        },
    }


@dataclass
class ProbeResult:
    ok: bool
    message: str
    models: list[str]
    chosen_model: str = ""


def probe_local_llm(base_url: str, preferred_model: str = RECOMMENDED_CPU_MODEL, api_key: str = "") -> ProbeResult:
    """Connect to the OpenAI-compatible server, list models, and measure latency."""
    clean_url, is_local = normalize_base_url(base_url)
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    t0 = time.perf_counter()
    try:
        with httpx.Client(timeout=4.0, trust_env=not is_local) as client:
            r = client.get(f"{clean_url}/models", headers=headers)
            r.raise_for_status()
            payload = r.json()
    except httpx.ConnectError:
        return ProbeResult(
            False,
            f"Nothing answered at {clean_url} — install/start Ollama (https://ollama.com) and run: ollama pull {preferred_model}",
            [],
        )
    except Exception as e:
        return ProbeResult(False, f"Server check failed at {clean_url}: {e}", [])

    ms = int((time.perf_counter() - t0) * 1000)
    models = [str(m.get("id", "")) for m in payload.get("data", []) if m.get("id")]
    if not models:
        return ProbeResult(
            False,
            f"Server answered in {ms} ms, but no models are installed yet. Run: ollama pull {preferred_model}",
            [],
        )
    want = (preferred_model or RECOMMENDED_CPU_MODEL).strip()
    if want in models:
        return ProbeResult(True, f"Ready in {ms} ms · model '{want}' available.", models, want)
    # Match ignoring ':latest' tag differences
    base_want = want.split(":")[0]
    partial = next((m for m in models if m.split(":")[0] == base_want), "")
    if partial:
        return ProbeResult(True, f"Ready in {ms} ms · matched '{partial}'.", models, partial)
    return ProbeResult(
        True,
        f"Server answered in {ms} ms, but '{want}' isn't pulled — will use '{models[0]}' (or run: ollama pull {want}).",
        models,
        models[0],
    )


class OfflineChatAgent:
    """Stateless-API multi-turn conversation + tool-execution loop for local/OpenAI endpoints."""

    MAX_HISTORY_MESSAGES = 24
    MAX_TOOL_ROUNDS = 5

    def __init__(
        self,
        base_url: str,
        model: str,
        system_prompt_fn: Callable[[], str],
        tools: dict[str, Tool],
        run_tool_fn: Callable[[str, dict], dict],
        api_key: str = "",
        max_tools: int = 18,
    ) -> None:
        self.base_url, self.is_local = normalize_base_url(base_url)
        self.model = model or RECOMMENDED_CPU_MODEL
        self._system_prompt_fn = system_prompt_fn
        self._tools = tools
        self._run_tool = run_tool_fn
        self.api_key = api_key
        self.max_tools = max_tools
        self._history: list[dict[str, Any]] = []

    def clear_history(self) -> None:
        self._history.clear()

    def run_turn(
        self,
        user_text: str,
        on_partial_text: Callable[[str], None] | None = None,
    ) -> str:
        """Send user_text, execute any requested tools (with loop guards), and return final reply."""
        probe = probe_local_llm(self.base_url, self.model, self.api_key)
        if not probe.ok:
            raise RuntimeError(probe.message)
        active_model = probe.chosen_model or self.model

        sys_msg = {
            "role": "system",
            "content": (
                self._system_prompt_fn()
                + "\n[OFFLINE ENGINE NOTE: Screen vision (describe_screen) is unavailable offline; "
                "use UI Automation (inspect_window_elements / click_element) or the mouse grid instead.]"
            ),
        }
        self._history.append({"role": "user", "content": user_text})
        if len(self._history) > self.MAX_HISTORY_MESSAGES:
            self._history = self._history[-self.MAX_HISTORY_MESSAGES:]

        tool_specs = select_tools_for_turn(self._tools, user_text, max_tools=self.max_tools)
        seen_calls: dict[str, dict] = {}
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

        with httpx.Client(timeout=60.0, trust_env=not self.is_local) as client:
            for round_idx in range(self.MAX_TOOL_ROUNDS + 1):
                allow_tools = round_idx < self.MAX_TOOL_ROUNDS and bool(tool_specs)
                body: dict[str, Any] = {
                    "model": active_model,
                    "messages": [sys_msg, *self._history],
                    "temperature": 0.2,
                }
                if allow_tools:
                    body["tools"] = tool_specs
                else:
                    # Final round cap: force a spoken summary from existing results
                    body["messages"] = [
                        *body["messages"],
                        {"role": "system", "content": "Now give a concise 1-sentence spoken answer summarizing what happened."},
                    ]

                resp = client.post(f"{self.base_url}/chat/completions", json=body, headers=headers)
                if resp.status_code == 400 and allow_tools:
                    # Fallback if the user picked a local model that doesn't support native tools
                    body.pop("tools", None)
                    resp = client.post(f"{self.base_url}/chat/completions", json=body, headers=headers)
                resp.raise_for_status()
                msg = resp.json()["choices"][0]["message"]

                tool_calls = msg.get("tool_calls") or []
                raw_content = msg.get("content") or ""
                clean_content = strip_thinking(raw_content)

                if not tool_calls:
                    reply = clean_content or "Done."
                    self._history.append({"role": "assistant", "content": reply})
                    if on_partial_text:
                        on_partial_text(reply)
                    return reply

                # Record assistant tool_calls message (without <think> clutter)
                self._history.append(
                    {
                        "role": "assistant",
                        "content": clean_content,
                        "tool_calls": tool_calls,
                    }
                )

                for tc in tool_calls:
                    fn = tc.get("function") or {}
                    t_name = str(fn.get("name", ""))
                    raw_args = fn.get("arguments") or "{}"
                    if isinstance(raw_args, str):
                        try:
                            parsed_args = json.loads(raw_args) if raw_args.strip() else {}
                        except json.JSONDecodeError:
                            parsed_args = {}
                    elif isinstance(raw_args, dict):
                        parsed_args = raw_args
                    else:
                        parsed_args = {}

                    sig = f"{t_name}:{json.dumps(parsed_args, sort_keys=True)}"
                    if sig in seen_calls:
                        # Duplicate tool call guard — return cached result, don't re-run!
                        out = dict(seen_calls[sig])
                        out["note"] = "Already executed in this turn; do not call again — reply to the user now."
                    else:
                        out = self._run_tool(t_name, parsed_args)
                        seen_calls[sig] = out

                    self._history.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.get("id", "call_1"),
                            "name": t_name,
                            "content": json.dumps(out, ensure_ascii=False),
                        }
                    )

        return "Done."
