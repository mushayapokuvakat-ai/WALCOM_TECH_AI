"""100% Local Offline Voice Engine (Whisper STT + Reflex/Ollama LLM + Piper/SAPI TTS).

Implements the exact same control surface and callbacks as LiveEngine so the HUD
and HybridEngine can swap between Cloud and Offline seamlessly.
"""
from __future__ import annotations

import logging
import queue
import random
import threading
import time

from ..dictation import DICTATION
from ..safety import CODE_WORDS, ConfirmRequest, Gate
from ..settings import Settings
from ..tools.apps import CATALOG
from ..tools.base import Risk, load_all_tools
from .audio_io import Microphone, Speaker
from .gemini_turn import GeminiTurnAgent
from .live_session import EngineCallbacks, _speak_local_notice
from .local_reflex import match_reflex_command
from .local_speech import LocalTTS, LocalWhisperSTT, SpeechSegmenter
from .native_brain import NATIVE_BRAIN, resolve_active_gguf_path
from .ollama_client import OfflineChatAgent
from .prompt import build_prompt
from .wake_word import match_wake_phrase

log = logging.getLogger("walcom.offline")


class OfflineEngine:
    """Runs local VAD -> faster-whisper -> LocalReflex / Ollama -> Piper / SAPI."""

    CONFIRM_TIMEOUT = 35.0

    def __init__(self, settings: Settings, callbacks: EngineCallbacks | None = None) -> None:
        self.settings = settings
        self.cb = callbacks or EngineCallbacks()
        self._tools = load_all_tools()
        CATALOG.load_async()

        self.gate = Gate(confirmer=self._confirm_action, on_event=self._handle_gate_event)
        self._confirm_lock = threading.Lock()
        self._pending_confirm: ConfirmRequest | None = None

        self._stt = LocalWhisperSTT(model_size=settings.whisper_model)
        self._tts = LocalTTS()
        self._segmenter = SpeechSegmenter()
        self._agent = OfflineChatAgent(
            base_url=settings.ollama_url,
            model=settings.ollama_model,
            system_prompt_fn=lambda: build_prompt(self.settings.assistant_name, self.settings.user_name),
            tools=self._tools,
            run_tool_fn=self.gate.run,
        )
        self._cloud_turn_agent = GeminiTurnAgent(
            api_key_fn=lambda: self.settings.api_key,
            system_prompt_fn=lambda: build_prompt(self.settings.assistant_name, self.settings.user_name),
            tools=self._tools,
            run_tool_fn=self.gate.run,
        )

        self._mic: Microphone | None = None
        self._speaker: Speaker | None = None
        self._work_q: queue.Queue[tuple[str, bytes | str]] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._stop_flag = threading.Event()
        self._cancel_tts = threading.Event()

        self._muted = False
        self._ptt_held = False
        self._sleeping = False
        self._last_activity = time.monotonic()

    # ── public controls ───────────────────────────────────────────────────
    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop_flag.is_set()

    @property
    def is_mic_open(self) -> bool:
        if self._pending_confirm is not None:
            return True
        if self.settings.mic_mode == "ptt":
            return self._ptt_held and not self._muted
        return not self._muted

    def start(self) -> None:
        if self.is_running:
            return
        self._stop_flag.clear()
        self._stt.model_size = self.settings.whisper_model or "base"
        self._agent = OfflineChatAgent(
            base_url=self.settings.ollama_url,
            model=self.settings.ollama_model,
            system_prompt_fn=lambda: build_prompt(self.settings.assistant_name, self.settings.user_name),
            tools=self._tools,
            run_tool_fn=self.gate.run,
        )
        self._sleeping = bool(self.settings.wake_word_enabled and self.settings.mic_mode != "ptt")
        self._last_activity = time.monotonic()
        self._thread = threading.Thread(target=self._worker_loop, name="walcom-offline", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_flag.set()
        self._cancel_tts.set()
        self._cancel_pending_confirm()
        self._work_q.put(("stop", b""))
        if self._thread and self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=3.0)
        self._cleanup_audio()
        self.cb.on_status("disconnected", "Stopped")

    def restart(self) -> None:
        self.stop()
        self.start()

    def set_muted(self, muted: bool) -> None:
        self._muted = bool(muted)
        if not self._muted:
            self._wake_up()
        self._refresh_listening_status()

    def toggle_mute(self) -> bool:
        if self.settings.mic_mode == "ptt":
            self._ptt_held = not self._ptt_held
            self._muted = False
        else:
            self._muted = not self._muted
        if self.is_mic_open:
            self._wake_up()
        self._refresh_listening_status()
        return self.is_mic_open

    def set_ptt(self, held: bool) -> None:
        if self.settings.mic_mode == "ptt":
            was_held = self._ptt_held
            self._ptt_held = bool(held)
            if held:
                self._wake_up()
            elif was_held:
                # Immediately finalize spoken audio on PTT key release!
                utt = self._segmenter.flush()
                if utt:
                    self._work_q.put(("audio", utt))
            self._refresh_listening_status()
        elif held:
            if self._sleeping:
                self._wake_up()
            else:
                self._muted = not self._muted
            self._refresh_listening_status()

    def send_text(self, text: str) -> None:
        clean = text.strip()
        if not clean:
            return
        self._wake_up()
        with self._confirm_lock:
            pending = self._pending_confirm
        if pending is not None:
            self.cb.on_transcript("user", clean, True)
            pending.hear(clean)
            return
        if not self.is_running:
            self.start()
        self._work_q.put(("text", clean))

    def _wake_up(self) -> None:
        self._sleeping = False
        self._last_activity = time.monotonic()

    # ── confirmations ─────────────────────────────────────────────────────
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

    # ── audio callbacks ───────────────────────────────────────────────────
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

        if (
            self._speaker is not None
            and self._speaker.is_active()
            and self._pending_confirm is None
        ):
            if self.settings.barge_in and level >= 0.032:
                # Real-time voice interruption (barge-in): cut speech immediately when user speaks
                self._cancel_tts.set()
                self._speaker.flush()
            elif not self.settings.barge_in:
                return

        utt = self._segmenter.feed(pcm, level)
        if utt is not None:
            # If a confirmation is blocking _worker_loop, transcribe on a side thread!
            with self._confirm_lock:
                confirm_waiting = self._pending_confirm is not None
            if confirm_waiting:
                threading.Thread(
                    target=self._transcribe_for_confirm, args=(utt,), daemon=True
                ).start()
            else:
                self._work_q.put(("audio", utt))

    def _transcribe_for_confirm(self, pcm: bytes) -> None:
        try:
            txt, _lang = self._stt.transcribe_pcm(pcm)
        except Exception:
            return
        if not txt:
            return
        self.cb.on_transcript("user", txt, True)
        with self._confirm_lock:
            pending = self._pending_confirm
        if pending is not None:
            pending.hear(txt)

    def _refresh_listening_status(self) -> None:
        if not self.is_running:
            return
        gguf = resolve_active_gguf_path(self.settings.native_model_path)
        if self.settings.engine_mode == "walcom_core":
            tier_lbl = f"WALCOM-Core ({gguf.stem if gguf else 'Auto-Setup'})"
        elif self.settings.engine_mode != "offline" and self.settings.api_key:
            tier_lbl = f"Lite-Quota ({self._cloud_turn_agent.last_model_used or 'gemini-2.5-flash-lite'})"
        elif gguf is not None:
            tier_lbl = f"WALCOM-Core ({gguf.stem})"
        else:
            tier_lbl = f"Offline ({self.settings.ollama_model})"
        if self._speaker and self._speaker.is_active():
            self.cb.on_status("speaking", f"SPEAKING | {tier_lbl.upper()}")
        elif self._sleeping:
            self.cb.on_status("muted", f"SLEEPING | SAY 'HEY {self.settings.assistant_name.upper()}'")
        elif self.is_mic_open:
            if DICTATION.enabled:
                self.cb.on_status("listening", "DICTATING (LOCAL) — SAY 'STOP DICTATION'")
            else:
                mode_lbl = "HOLD CTRL+SPACE" if self.settings.mic_mode == "ptt" else "LISTENING"
                self.cb.on_status("listening", f"{mode_lbl} | {tier_lbl.upper()}")
        else:
            self.cb.on_status("muted", f"MIC MUTED | {tier_lbl.upper()}")

    # ── main worker loop ──────────────────────────────────────────────────
    def _worker_loop(self) -> None:
        self.cb.on_status("connecting", "Starting offline speech engine…")
        try:
            self._stt.ensure_loaded(on_progress=lambda m: self.cb.on_status("connecting", m))
            self._start_audio()
        except Exception as e:
            log.exception("offline engine init failed")
            self.cb.on_status("error", f"Offline speech init failed: {e}")
            return

        self._refresh_listening_status()
        if self.settings.engine_mode == "walcom_core":
            threading.Thread(target=self._prewarm_native_brain, name="walcom-core-warm", daemon=True).start()

        while not self._stop_flag.is_set():
            # Auto-sleep check after idle timeout when wake word is enabled
            if (
                self.settings.wake_word_enabled
                and not self._sleeping
                and self.settings.mic_mode != "ptt"
                and not DICTATION.enabled
                and (time.monotonic() - self._last_activity) > max(30, self.settings.wake_sleep_seconds)
            ):
                self._sleeping = True
                self._refresh_listening_status()

            try:
                kind, payload = self._work_q.get(timeout=1.0)
            except queue.Empty:
                continue

            if kind == "stop" or self._stop_flag.is_set():
                break

            lang = "en"
            if kind == "audio":
                try:
                    user_text, lang = self._stt.transcribe_pcm(payload)  # type: ignore[arg-type]
                except Exception as e:
                    log.warning("local STT error: %s", e)
                    continue
                if not user_text:
                    continue
            else:
                user_text = str(payload).strip()

            # Wake-word gate when sleeping
            if self._sleeping:
                woke, trailing = match_wake_phrase(user_text, self.settings.assistant_name)
                if not woke:
                    continue
                self._wake_up()
                if not trailing:
                    self.cb.on_transcript("user", user_text, True)
                    self._speak_reply("Yes?", lang)
                    self._refresh_listening_status()
                    continue
                user_text = trailing

            self._last_activity = time.monotonic()

            # Dictation mode
            if DICTATION.enabled:
                self.cb.on_transcript("user", user_text, True)
                d_kind, desc = DICTATION.handle_utterance(user_text)
                if desc:
                    self.cb.on_tool_event("dictation", {"text": user_text}, {"status": "done", "message": desc})
                if d_kind == "exit":
                    self._speak_reply("Dictation mode off.", lang)
                self._refresh_listening_status()
                continue

            self.cb.on_transcript("user", user_text, True)
            self._process_command(user_text, lang)
            self._last_activity = time.monotonic()
            self._refresh_listening_status()

    def _prewarm_native_brain(self) -> None:
        """Auto-download (first run) & warm up WALCOM-Core C++ brain in RAM right on launch."""
        if self._stop_flag.is_set():
            return
        try:
            NATIVE_BRAIN.ensure_started(
                model_url=self.settings.native_model_url,
                custom_path=self.settings.native_model_path,
                on_progress=lambda st: self.cb.on_status("connecting", st),
            )
            if not self._stop_flag.is_set():
                self._refresh_listening_status()
        except Exception as e:
            log.warning("WALCOM-Core startup prewarm deferred: %s", e)

    def _run_native_brain_turn(self, user_text: str) -> str:
        base_url, model_id = NATIVE_BRAIN.ensure_started(
            model_url=self.settings.native_model_url,
            custom_path=self.settings.native_model_path,
            on_progress=lambda st: self.cb.on_status("connecting", st),
        )
        self.cb.on_status("thinking", f"THINKING | WALCOM-CORE ({model_id.upper()})")
        if self._agent.base_url != base_url:
            self._agent = OfflineChatAgent(
                base_url=base_url,
                model=model_id,
                system_prompt_fn=lambda: build_prompt(self.settings.assistant_name, self.settings.user_name),
                tools=self._tools,
                run_tool_fn=self.gate.run,
            )
        return self._agent.run_turn(
            user_text,
            on_partial_text=lambda t: self.cb.on_transcript("assistant", t, False),
        )

    def _process_command(self, user_text: str, lang: str) -> None:
        self.cb.on_status("thinking", "THINKING...")
        # 1. Instant local reflex check (<10 ms, 0 quota, works without Ollama or internet!)
        reflex = match_reflex_command(user_text)
        if reflex is not None:
            tool_name, tool_args = reflex
            out = self.gate.run(tool_name, tool_args)
            reply = str(out.get("message") or "Done.")
            self.cb.on_transcript("assistant", reply, True)
            self._speak_reply(reply, lang)
            return

        # 2. Dedicated Self-Owned WALCOM-Core Native Brain mode (Option A auto-download + embedded C++ llama.cpp)
        if self.settings.engine_mode == "walcom_core":
            try:
                reply = self._run_native_brain_turn(user_text)
                self.cb.on_transcript("assistant", reply, True)
                self._speak_reply(reply, lang)
                return
            except Exception as nb_err:
                err_msg = f"WALCOM-Core setup/inference error: {nb_err}"
                self.cb.on_transcript("assistant", err_msg, True)
                self._speak_reply("I couldn't start the local WALCOM Core model yet. Check your internet for the one-time model download or import a GGUF file in Settings.", lang)
                return

        # 3. Low-Quota Gemini Flash-Lite / Flash REST fallback (when in Hybrid / Cloud / Lite-Cloud)
        if self.settings.engine_mode not in ("offline", "walcom_core") and self.settings.api_key:
            try:
                reply = self._cloud_turn_agent.run_turn(
                    user_text,
                    on_partial_text=lambda t: self.cb.on_transcript("assistant", t, False),
                )
                self.cb.on_transcript("assistant", reply, True)
                self._speak_reply(reply, lang)
                return
            except Exception as cloud_err:
                log.warning("GeminiTurnAgent fallback unavailable (%s) -> trying local brain", cloud_err)

        # 4. If a WALCOM-Core .gguf model is already downloaded locally, use it automatically before external Ollama!
        if resolve_active_gguf_path(self.settings.native_model_path) is not None:
            try:
                reply = self._run_native_brain_turn(user_text)
                self.cb.on_transcript("assistant", reply, True)
                self._speak_reply(reply, lang)
                return
            except Exception as nb_err:
                log.warning("Embedded GGUF fallback failed (%s) -> trying external Ollama", nb_err)

        # 5. Full 100% local external LLM (Ollama / OpenAI-compatible server)
        try:
            reply = self._agent.run_turn(
                user_text,
                on_partial_text=lambda t: self.cb.on_transcript("assistant", t, False),
            )
            self.cb.on_transcript("assistant", reply, True)
            self._speak_reply(reply, lang)
        except Exception as e:
            err_msg = str(e)
            self.cb.on_transcript("assistant", err_msg, True)
            self._speak_reply(
                "Local brain is not downloaded yet. Open Settings and click Download WALCOM-Core Brain or select WALCOM-Core mode.",
                lang,
            )

    def _speak_reply(self, text: str, lang: str) -> None:
        if not text or not self._speaker:
            return
        self._cancel_tts.clear()
        self.cb.on_status("speaking", "Speaking · Offline")
        self._tts.synthesize_stream(
            text,
            lang=lang,
            on_pcm_24k=self._speaker.play,
            cancel_event=self._cancel_tts,
        )
        # Wait briefly while speaker buffer drains so self-echo guard stays active
        deadline = time.monotonic() + 15.0
        while self._speaker and self._speaker.is_active() and time.monotonic() < deadline:
            if self._stop_flag.is_set():
                break
            time.sleep(0.06)
