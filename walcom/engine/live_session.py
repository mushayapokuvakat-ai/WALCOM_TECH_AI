"""Gemini Live real-time voice + tool-calling engine for WALCOM.

Runs an asyncio event loop on its own background thread so the UI thread and
blocking Win32 tool calls never starve audio streaming or WebSocket heartbeats.
"""
from __future__ import annotations

import asyncio
import logging
import random
import sys
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

from google import genai
from google.genai import types

from ..dictation import DICTATION
from ..safety import CODE_WORDS, ConfirmRequest, Gate
from ..settings import Settings
from ..tools.apps import CATALOG
from ..tools.base import Risk, load_all_tools
from .audio_io import Microphone, Speaker
from .prompt import build_prompt

log = logging.getLogger("walcom.live")


def _speak_local_notice(text: str) -> None:
    """Speak a short safety prompt via Windows SAPI when Gemini is mid-tool-call."""
    if sys.platform != "win32":
        return

    def _worker() -> None:
        try:
            import pythoncom  # type: ignore
            import win32com.client  # type: ignore

            pythoncom.CoInitialize()
            try:
                voice = win32com.client.Dispatch("SAPI.SpVoice")
                voice.Rate = int(Settings.load().speech_rate)
                voice.Speak(text)
            finally:
                pythoncom.CoUninitialize()
        except Exception:
            log.debug("local SAPI notice unavailable", exc_info=True)

    threading.Thread(target=_worker, name="walcom-sapi-notice", daemon=True).start()


@dataclass
class EngineCallbacks:
    on_status: Callable[[str, str], None] = lambda s, d="": None
    on_transcript: Callable[[str, str, bool], None] = lambda r, t, f: None
    on_tool_event: Callable[[str, dict, dict], None] = lambda n, a, r: None
    on_confirm: Callable[[ConfirmRequest | None], None] = lambda req: None
    on_levels: Callable[[float, float], None] = lambda m, s: None


class LiveEngine:
    """Manages audio I/O, Gemini Live WebSocket session, tool dispatch, and confirmations."""

    CONFIRM_TIMEOUT = 35.0

    def __init__(self, settings: Settings, callbacks: EngineCallbacks | None = None) -> None:
        self.settings = settings
        self.cb = callbacks or EngineCallbacks()
        self._tools = load_all_tools()
        CATALOG.load_async()

        self.gate = Gate(confirmer=self._confirm_action, on_event=self._handle_gate_event)
        self._confirm_lock = threading.Lock()
        self._pending_confirm: ConfirmRequest | None = None

        self._mic: Microphone | None = None
        self._speaker: Speaker | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._stop_flag = threading.Event()
        self._audio_queue: asyncio.Queue[bytes] | None = None
        self._text_queue: asyncio.Queue[str] | None = None

        # Mic gating state + silence quota saver (stops streaming dead-air room silence)
        self._muted = False
        self._ptt_held = False
        self._resume_handle: str | None = None
        self._active_model: str = ""
        self._voice_hangover_chunks = 0

    # ── public controls (thread-safe, called from UI or hotkey) ───────────
    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop_flag.is_set()

    @property
    def is_mic_open(self) -> bool:
        if self._pending_confirm is not None:
            return True  # always hear spoken yes / cancel during confirmation
        mode = self.settings.mic_mode
        if mode == "ptt":
            return self._ptt_held and not self._muted
        return not self._muted

    def start(self) -> None:
        if self.is_running:
            return
        if not self.settings.api_key:
            self.cb.on_status("error", "Add your Gemini API key in Settings to connect.")
            return
        self._stop_flag.clear()
        if self.settings.mic_mode == "toggle":
            self._muted = False
        self._thread = threading.Thread(target=self._run_thread, name="walcom-live", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_flag.set()
        self._cancel_pending_confirm()
        loop = self._loop
        if loop and loop.is_running():
            loop.call_soon_threadsafe(self._wake_queues)
        if self._thread and self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=3.0)
        self._cleanup_audio()
        self.cb.on_status("disconnected", "Stopped")

    def restart(self) -> None:
        self.stop()
        self._resume_handle = None
        self.start()

    def set_muted(self, muted: bool) -> None:
        self._muted = bool(muted)
        self._refresh_listening_status()

    def toggle_mute(self) -> bool:
        if self.settings.mic_mode == "ptt":
            # In PTT mode, clicking the button toggles hands-free override vs PTT
            self._ptt_held = not self._ptt_held
            self._muted = False
        else:
            self._muted = not self._muted
        self._refresh_listening_status()
        return self.is_mic_open

    def set_ptt(self, held: bool) -> None:
        if self.settings.mic_mode == "ptt":
            self._ptt_held = bool(held)
            self._refresh_listening_status()
        elif held:
            # In 'always' or 'toggle' mode, pressing Ctrl+Space toggles mute
            self._muted = not self._muted
            self._refresh_listening_status()

    def send_text(self, text: str) -> None:
        clean = text.strip()
        if not clean:
            return
        with self._confirm_lock:
            pending = self._pending_confirm
        if pending is not None:
            self.cb.on_transcript("user", clean, True)
            pending.hear(clean)
            return
        if DICTATION.enabled:
            self.cb.on_transcript("user", clean, True)
            kind, desc = DICTATION.handle_utterance(clean)
            if desc:
                self.cb.on_tool_event("dictation", {"text": clean}, {"status": "done", "message": desc})
            if kind == "exit" and self.settings.speak_confirmations:
                _speak_local_notice("Dictation mode off.")
            self._refresh_listening_status()
            return
        if not self.is_running:
            self.start()
            # Give the thread a moment to create its queues
            for _ in range(20):
                if self._text_queue is not None:
                    break
                time.sleep(0.05)
        loop, q = self._loop, self._text_queue
        if loop and q is not None:
            self.cb.on_transcript("user", clean, True)
            loop.call_soon_threadsafe(q.put_nowait, clean)

    # ── safety gate integration ───────────────────────────────────────────
    def _handle_gate_event(self, name: str, args: dict, result: dict) -> None:
        self.cb.on_tool_event(name, args, result)

    def _confirm_action(self, prompt: str, risk: Risk) -> bool:
        code = random.choice(CODE_WORDS)
        req = ConfirmRequest(prompt=prompt, risk=risk, code=code)
        with self._confirm_lock:
            self._pending_confirm = req
        self.cb.on_confirm(req)
        if self.settings.speak_confirmations:
            phrase = f"say confirm {code}" if risk >= Risk.CRITICAL else "say yes"
            _speak_local_notice(f"{prompt} To proceed, {phrase}, or say cancel.")
        req.event.wait(timeout=self.CONFIRM_TIMEOUT)
        with self._confirm_lock:
            if self._pending_confirm is req:
                self._pending_confirm = None
        self.cb.on_confirm(None)
        return bool(req.answer)

    def _cancel_pending_confirm(self) -> None:
        with self._confirm_lock:
            req = self._pending_confirm
            self._pending_confirm = None
        if req is not None:
            req.resolve(False)
            self.cb.on_confirm(None)

    # ── audio & thread lifecycle ──────────────────────────────────────────
    def _wake_queues(self) -> None:
        if self._audio_queue is not None:
            try:
                self._audio_queue.put_nowait(b"")
            except asyncio.QueueFull:
                pass
        if self._text_queue is not None:
            try:
                self._text_queue.put_nowait("")
            except asyncio.QueueFull:
                pass

    def _start_audio(self) -> None:
        self._speaker = Speaker(device=self.settings.output_device)
        self._speaker.start()
        self._mic = Microphone(on_chunk=self._on_mic_chunk, device=self.settings.input_device)
        self._mic.start()

    def _cleanup_audio(self) -> None:
        if self._mic is not None:
            self._mic.stop()
            self._mic = None
        if self._speaker is not None:
            self._speaker.stop()
            self._speaker = None
        self.cb.on_levels(0.0, 0.0)

    def _on_mic_chunk(self, pcm: bytes, level: float) -> None:
        spk_lvl = self._speaker.level if self._speaker else 0.0
        mic_open = self.is_mic_open
        self.cb.on_levels(level if mic_open else 0.0, spk_lvl)
        if not mic_open or self._stop_flag.is_set():
            return
        # Self-echo guard: while WALCOM is speaking out loud, don't feed its own
        # voice back into the microphone unless the user opted into barge-in
        # (headphones) or a confirmation prompt is waiting.
        if (
            self._speaker is not None
            and self._speaker.is_active()
            and not self.settings.barge_in
            and self._pending_confirm is None
        ):
            return

        # Quota-saver silence gate: in Always-Listening mode, only stream PCM frames
        # while voice energy is present (+ 1.4 s trailing hangover so Gemini's turn-end VAD triggers cleanly).
        if self.settings.mic_mode != "ptt" and self._pending_confirm is None:
            if level >= 0.007:
                self._voice_hangover_chunks = 35  # 35 * 40ms = 1.4s trailing silence
            elif self._voice_hangover_chunks > 0:
                self._voice_hangover_chunks -= 1
            else:
                return

        loop, q = self._loop, self._audio_queue
        if loop is not None and q is not None:
            loop.call_soon_threadsafe(self._enqueue_audio, pcm)

    def _enqueue_audio(self, pcm: bytes) -> None:
        q = self._audio_queue
        if q is None:
            return
        if q.full():
            try:
                q.get_nowait()  # drop oldest 40 ms frame rather than building latency
            except asyncio.QueueEmpty:
                pass
        try:
            q.put_nowait(pcm)
        except asyncio.QueueFull:
            pass

    def _refresh_listening_status(self) -> None:
        if not self.is_running:
            return
        if self._speaker and self._speaker.is_active():
            self.cb.on_status("speaking", f"Speaking ({self._active_model})")
        elif self.is_mic_open:
            if DICTATION.enabled:
                self.cb.on_status("listening", "DICTATING — SAY 'STOP DICTATION' TO EXIT")
            else:
                hint = "Hold Ctrl+Space" if self.settings.mic_mode == "ptt" else "Listening"
                self.cb.on_status("listening", f"{hint} · {self._active_model}")
        else:
            hint = "Hold Ctrl+Space to talk" if self.settings.mic_mode == "ptt" else "Mic muted (Ctrl+Space)"
            self.cb.on_status("muted", hint)

    # ── asyncio session loop ──────────────────────────────────────────────
    def _run_thread(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._session_supervisor())
        except Exception as e:
            log.exception("live loop crashed")
            self.cb.on_status("error", str(e))
        finally:
            self._cleanup_audio()
            try:
                loop.close()
            except Exception:
                pass
            self._loop = None

    def _build_config(self, rich: bool = True) -> dict[str, Any]:
        decls = [t.declaration() for t in self._tools.values()]
        tools: list[dict[str, Any]] = [{"function_declarations": decls}]
        if rich and self.settings.google_search:
            tools.append({"google_search": {}})

        cfg: dict[str, Any] = {
            "response_modalities": ["AUDIO"],
            "system_instruction": build_prompt(self.settings.assistant_name, self.settings.user_name),
            "speech_config": {
                "voice_config": {
                    "prebuilt_voice_config": {"voice_name": self.settings.voice or "Puck"}
                }
            },
            "input_audio_transcription": {},
            "output_audio_transcription": {},
            "tools": tools,
        }
        if rich:
            cfg["context_window_compression"] = {"sliding_window": {}}
            if self._resume_handle:
                cfg["session_resumption"] = {"handle": self._resume_handle}
            else:
                cfg["session_resumption"] = {}
        return cfg

    async def _session_supervisor(self) -> None:
        self._audio_queue = asyncio.Queue(maxsize=40)
        self._text_queue = asyncio.Queue(maxsize=20)
        try:
            self._start_audio()
        except Exception as e:
            log.exception("audio init failed")
            self.cb.on_status("error", f"Audio device error: {e}")
            return

        client = genai.Client(api_key=self.settings.api_key)
        candidates = self.settings.model_candidates()
        backoff = 1.5
        quota_blocked_until: dict[str, float] = {}

        while not self._stop_flag.is_set():
            last_err: Exception | None = None
            connected_cleanly = False
            quota_exhausted = False
            now_m = time.monotonic()
            active_candidates = [m for m in candidates if now_m >= quota_blocked_until.get(m, 0.0)]
            if not active_candidates:
                # All Live audio models are currently in quota cooldown -> trigger immediate Lite-Quota failover
                self.cb.on_status("error", "Connection failed: Gemini Live audio quota exceeded on all preview models.")
                await asyncio.sleep(15.0)
                continue

            for model in active_candidates:
                if self._stop_flag.is_set():
                    return
                for rich in (True, False):
                    if self._stop_flag.is_set():
                        return
                    self.cb.on_status("connecting", f"Connecting to {model}...")
                    try:
                        cfg = self._build_config(rich=rich)
                        async with client.aio.live.connect(model=model, config=cfg) as session:
                            backoff = 1.5
                            self._active_model = model
                            self._refresh_listening_status()
                            await self._Pump(self, session).run()
                        connected_cleanly = True
                        break
                    except Exception as e:
                        last_err = e
                        msg = str(e).lower()
                        # Bad API key: stop immediately instead of cycling models.
                        if "api_key_invalid" in msg or "api key not valid" in msg or "401" in msg:
                            self.cb.on_status("error", "Invalid Gemini API key — check Settings.")
                            self._stop_flag.set()
                            return
                        # Model quota exceeded -> quarantine this model for 15 min & rotate immediately!
                        if any(
                            tok in msg
                            for tok in ("exceeded your current quota", "resource_exhausted", "429", "quota")
                        ):
                            quota_blocked_until[model] = time.monotonic() + 900.0
                            quota_exhausted = True
                            log.info("Live quota reached on %s; rotating to fallback model.", model)
                            break
                        log.warning("connect/session error on %s (rich=%s): %s", model, rich, e)
                        if any(tok in msg for tok in ("404", "not found", "no longer available")):
                            quota_blocked_until[model] = time.monotonic() + 3600.0
                            break
                        # Otherwise if rich=True failed on config shape, retry with rich=False.
                if connected_cleanly:
                    break

            if self._stop_flag.is_set():
                return
            if not connected_cleanly:
                err_txt = str(last_err) if last_err else "Could not reach Gemini Live."
                self.cb.on_status("error", f"Connection failed: {err_txt[:120]}")
                sleep_s = 15.0 if quota_exhausted else min(backoff, 15.0)
                await asyncio.sleep(sleep_s)
                backoff = min(backoff * 1.8, 15.0)
            else:
                # Session ended normally (e.g. server go_away / timeout) -> seamless reconnect
                await asyncio.sleep(0.4)

    class _Pump:
        """Runs send_audio, send_text and receive concurrently on an open Live session."""

        def __init__(self, eng: "LiveEngine", session: Any) -> None:
            self.eng = eng
            self.session = session
            self._in_buf = ""
            self._out_buf = ""
            self._dictating_turn = False
            self._tool_tasks: set[asyncio.Task] = set()

        async def run(self) -> None:
            tasks = [
                asyncio.create_task(self._send_audio_loop()),
                asyncio.create_task(self._send_text_loop()),
                asyncio.create_task(self._receive_loop()),
            ]
            try:
                _done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for p in pending:
                    p.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
                for d in _done:
                    if not d.cancelled() and d.exception():
                        raise d.exception()  # type: ignore[misc]
            finally:
                rem = list(self._tool_tasks)
                for t in rem:
                    t.cancel()
                if rem:
                    await asyncio.gather(*rem, return_exceptions=True)

        async def _send_audio_loop(self) -> None:
            q = self.eng._audio_queue
            assert q is not None
            while not self.eng._stop_flag.is_set():
                pcm = await q.get()
                if not pcm or self.eng._stop_flag.is_set():
                    continue
                await self.session.send_realtime_input(
                    audio=types.Blob(data=pcm, mime_type="audio/pcm;rate=16000")
                )

        async def _send_text_loop(self) -> None:
            q = self.eng._text_queue
            assert q is not None
            while not self.eng._stop_flag.is_set():
                txt = await q.get()
                if not txt or self.eng._stop_flag.is_set():
                    continue
                await self.session.send_realtime_input(text=txt)

        async def _receive_loop(self) -> None:
            while not self.eng._stop_flag.is_set():
                async for msg in self.session.receive():
                    if self.eng._stop_flag.is_set():
                        return
                    self._handle_message(msg)
                # End of one model turn — flush any open transcript bubbles
                if self._in_buf.strip():
                    self._flush_user_turn()
                if self._out_buf.strip():
                    self.eng.cb.on_transcript("assistant", self._out_buf.strip(), True)
                    self._out_buf = ""
                self._dictating_turn = False
                self.eng._refresh_listening_status()

        def _flush_user_turn(self) -> None:
            utterance = self._in_buf.strip()
            self._in_buf = ""
            if not utterance:
                return
            self.eng.cb.on_transcript("user", utterance, True)
            if self._dictating_turn:
                t = asyncio.create_task(self._run_dictation(utterance))
                self._tool_tasks.add(t)
                t.add_done_callback(self._tool_tasks.discard)

        async def _run_dictation(self, utterance: str) -> None:
            kind, desc = await asyncio.to_thread(DICTATION.handle_utterance, utterance)
            if desc:
                self.eng.cb.on_tool_event(
                    "dictation", {"text": utterance}, {"status": "done", "message": desc}
                )
            if kind == "exit" and self.eng.settings.speak_confirmations:
                _speak_local_notice("Dictation mode off.")
            self.eng._refresh_listening_status()

        def _handle_message(self, msg: types.LiveServerMessage) -> None:
            if msg.session_resumption_update and msg.session_resumption_update.new_handle:
                self.eng._resume_handle = msg.session_resumption_update.new_handle

            sc = msg.server_content
            if sc is not None:
                if sc.interrupted and self.eng._speaker:
                    self.eng._speaker.flush()
                    if self._out_buf.strip():
                        self.eng.cb.on_transcript("assistant", self._out_buf.strip() + " …", True)
                    self._out_buf = ""

                if sc.input_transcription and sc.input_transcription.text:
                    if not self._in_buf:
                        self._dictating_turn = DICTATION.enabled
                    chunk = sc.input_transcription.text
                    self._in_buf += chunk
                    self.eng.cb.on_transcript("user", self._in_buf.strip(), False)
                    with self.eng._confirm_lock:
                        pending = self.eng._pending_confirm
                    if pending is not None:
                        pending.hear(chunk)

                if sc.model_turn and sc.model_turn.parts:
                    if self._in_buf.strip():
                        self._flush_user_turn()
                    if not self._dictating_turn:
                        for part in sc.model_turn.parts:
                            inline = getattr(part, "inline_data", None)
                            if inline and inline.data and self.eng._speaker:
                                self.eng.cb.on_status("speaking", f"Speaking ({self.eng._active_model})")
                                self.eng._speaker.play(inline.data)

                if sc.output_transcription and sc.output_transcription.text:
                    if self._in_buf.strip():
                        self._flush_user_turn()
                    if not self._dictating_turn:
                        self._out_buf += sc.output_transcription.text
                        self.eng.cb.on_transcript("assistant", self._out_buf.strip(), False)

                if sc.turn_complete:
                    if self._in_buf.strip():
                        self._flush_user_turn()
                    if self._out_buf.strip():
                        self.eng.cb.on_transcript("assistant", self._out_buf.strip(), True)
                        self._out_buf = ""

            if msg.tool_call and msg.tool_call.function_calls:
                if self._in_buf.strip():
                    self._flush_user_turn()
                if self._dictating_turn:
                    # Acknowledge & ignore model tool calls while user is dictating prose
                    t = asyncio.create_task(self._noop_tools(msg.tool_call.function_calls))
                else:
                    t = asyncio.create_task(self._dispatch_tools(msg.tool_call.function_calls))
                self._tool_tasks.add(t)
                t.add_done_callback(self._tool_tasks.discard)

        async def _noop_tools(self, calls: list[types.FunctionCall]) -> None:
            responses = [
                types.FunctionResponse(
                    id=c.id,
                    name=c.name or "",
                    response={"status": "done", "message": "User is in dictation mode; handled locally."},
                )
                for c in calls
            ]
            try:
                await self.session.send_tool_response(function_responses=responses)
            except Exception:
                pass

        async def _dispatch_tools(self, calls: list[types.FunctionCall]) -> None:
            self.eng.cb.on_status("thinking", f"Running {', '.join(c.name or 'tool' for c in calls)}…")
            responses: list[types.FunctionResponse] = []
            for call in calls:
                name = call.name or ""
                args = dict(call.args) if call.args else {}
                out = await asyncio.to_thread(self.eng.gate.run, name, args)
                responses.append(
                    types.FunctionResponse(id=call.id, name=name, response=out)
                )
            try:
                await self.session.send_tool_response(function_responses=responses)
            except Exception:
                log.warning("send_tool_response failed (session may have closed)", exc_info=True)
            self.eng._refresh_listening_status()
