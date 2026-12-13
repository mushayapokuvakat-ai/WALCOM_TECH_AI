"""Hybrid Engine Orchestrator: Cloud (Gemini Live) + Automatic Offline Failover + Wake Word.

Gives WalcomHUD one unified engine interface while managing:
  * 'hybrid' mode: runs Gemini Live by default; if internet/Gemini drops (and API key
    itself isn't invalid), fails over automatically to OfflineEngine, and probes every
    45 s when idle to switch back to Gemini Live once connectivity returns!
  * 'cloud' mode : Gemini Live only.
  * 'offline' mode: 100% local OfflineEngine only (zero cloud traffic).
  * Wake Word ('Hey WALCOM') in Cloud/Hybrid mode: when asleep, stops cloud streaming
    completely and listens locally via CPU Whisper until woken!
"""
from __future__ import annotations

import logging
import socket
import threading
import time

from ..dictation import DICTATION
from ..settings import Settings
from .audio_io import Microphone
from .live_session import EngineCallbacks, LiveEngine
from .local_speech import LocalWhisperSTT, SpeechSegmenter
from .offline_session import OfflineEngine
from .wake_word import match_wake_phrase

log = logging.getLogger("walcom.hybrid")


def is_cloud_reachable(timeout: float = 2.5) -> bool:
    """Fast TCP handshake check to generativelanguage.googleapis.com:443."""
    try:
        with socket.create_connection(("generativelanguage.googleapis.com", 443), timeout=timeout):
            return True
    except OSError:
        return False


class HybridEngine:
    """Unified voice engine with Cloud <-> Offline automatic failover and local Wake Word."""

    RECOVERY_CHECK_SECONDS = 45.0
    QUOTA_COOLDOWN_SECONDS = 900.0  # 15 min cooldown before re-probing Live WebSocket after 1011 quota error

    def __init__(self, settings: Settings, callbacks: EngineCallbacks | None = None) -> None:
        self.settings = settings
        self.cb = callbacks or EngineCallbacks()
        self._lock = threading.RLock()
        self._active: LiveEngine | OfflineEngine | None = None
        self._active_kind: str = "none"   # "cloud" | "offline" | "wake_standby" | "none"
        self._failed_over = False
        self._quota_cooldown_until = 0.0
        self._stop_flag = threading.Event()
        self._monitor_thread: threading.Thread | None = None
        self._last_interaction = time.monotonic()

        # Dedicated local wake-standby listener (used when Cloud mode goes to sleep)
        self._wake_mic: Microphone | None = None
        self._wake_seg = SpeechSegmenter()
        self._wake_stt = LocalWhisperSTT(model_size="tiny")

    @property
    def is_running(self) -> bool:
        with self._lock:
            if self._active_kind == "wake_standby":
                return not self._stop_flag.is_set()
            return self._active is not None and self._active.is_running

    @property
    def is_mic_open(self) -> bool:
        with self._lock:
            if self._active_kind == "wake_standby":
                return False
            return self._active.is_mic_open if self._active else False

    def start(self) -> None:
        with self._lock:
            if self.is_running:
                return
            self._stop_flag.clear()
            self._failed_over = False
            self._last_interaction = time.monotonic()

            mode = self.settings.engine_mode
            if self.settings.wake_word_enabled and self.settings.mic_mode != "ptt" and mode not in ("offline", "walcom_core"):
                self._enter_wake_standby()
            else:
                self._start_preferred_backend()

            if self._monitor_thread is None or not self._monitor_thread.is_alive():
                self._monitor_thread = threading.Thread(
                    target=self._supervisor_loop, name="walcom-hybrid-mon", daemon=True
                )
                self._monitor_thread.start()

    def stop(self) -> None:
        self._stop_flag.set()
        with self._lock:
            self._stop_wake_standby()
            eng = self._active
            self._active = None
            self._active_kind = "none"
        if eng is not None:
            eng.stop()
        self.cb.on_status("disconnected", "Stopped")

    def restart(self) -> None:
        self.stop()
        self.start()

    def set_muted(self, muted: bool) -> None:
        self._last_interaction = time.monotonic()
        with self._lock:
            if self._active_kind == "wake_standby" and not muted:
                self._wake_from_standby("")
                return
            if self._active:
                self._active.set_muted(muted)

    def toggle_mute(self) -> bool:
        self._last_interaction = time.monotonic()
        with self._lock:
            if self._active_kind == "wake_standby":
                self._wake_from_standby("")
                return True
            return self._active.toggle_mute() if self._active else False

    def set_ptt(self, held: bool) -> None:
        self._last_interaction = time.monotonic()
        with self._lock:
            if self._active_kind == "wake_standby" and held:
                self._wake_from_standby("")
                return
            if self._active:
                self._active.set_ptt(held)

    def send_text(self, text: str) -> None:
        self._last_interaction = time.monotonic()
        with self._lock:
            if self._active_kind == "wake_standby":
                self._wake_from_standby(text)
                return
            if self._active is None:
                self._start_preferred_backend()
            eng = self._active
        if eng is not None:
            eng.send_text(text)

    def _refresh_listening_status(self) -> None:
        with self._lock:
            if self._active_kind == "wake_standby":
                self.cb.on_status("muted", f"Sleeping · Say 'Hey {self.settings.assistant_name}'")
            elif self._active is not None:
                self._active._refresh_listening_status()

    # ── backend switching ─────────────────────────────────────────────────
    def _wrapped_callbacks(self, backend: str) -> EngineCallbacks:
        def on_status(state: str, detail: str = "") -> None:
            if state in ("speaking", "thinking"):
                self._last_interaction = time.monotonic()
            is_quota_err = any(
                k in detail.lower() for k in ("exceeded your current quota", "resource_exhausted", "429", "quota")
            )
            if (
                backend == "cloud"
                and state == "error"
                and (self.settings.engine_mode == "hybrid" or is_quota_err)
                and "invalid gemini api key" not in detail.lower()
                and not self._stop_flag.is_set()
            ):
                if is_quota_err:
                    self._quota_cooldown_until = time.monotonic() + self.QUOTA_COOLDOWN_SECONDS
                threading.Thread(
                    target=self._failover_to_offline, args=(detail, is_quota_err), daemon=True
                ).start()
                return
            if backend == "offline" and self._failed_over and state == "listening":
                detail = detail.replace("Offline", "Offline Fallback")
            self.cb.on_status(state, detail)

        def on_transcript(role: str, text: str, finished: bool) -> None:
            self._last_interaction = time.monotonic()
            self.cb.on_transcript(role, text, finished)

        return EngineCallbacks(
            on_status=on_status,
            on_transcript=on_transcript,
            on_tool_event=self.cb.on_tool_event,
            on_confirm=self.cb.on_confirm,
            on_levels=self.cb.on_levels,
        )

    def _start_preferred_backend(self) -> None:
        mode = self.settings.engine_mode
        if mode in ("offline", "lite_cloud", "walcom_core"):
            self._switch_to("offline", failed_over=False)
            return
        if mode == "hybrid" and (not self.settings.api_key or not is_cloud_reachable()):
            self._switch_to("offline", failed_over=True)
            return
        self._switch_to("cloud", failed_over=False)

    def _switch_to(self, target: str, failed_over: bool) -> None:
        with self._lock:
            self._stop_wake_standby()
            old = self._active
            self._active = None
            self._active_kind = target
            self._failed_over = failed_over

        if old is not None:
            old.stop()

        if self._stop_flag.is_set():
            return

        with self._lock:
            if target == "offline":
                eng: LiveEngine | OfflineEngine = OfflineEngine(
                    self.settings, self._wrapped_callbacks("offline")
                )
            else:
                eng = LiveEngine(self.settings, self._wrapped_callbacks("cloud"))
            self._active = eng
        eng.start()

    def _failover_to_offline(self, reason: str, is_quota: bool = False) -> None:
        with self._lock:
            if self._active_kind == "offline" or self._stop_flag.is_set():
                return
        log.warning("Cloud Live failed (%s) -> failing over to Lite-Quota / Local Voice pipeline", reason)
        msg = (
            "Gemini Live audio quota reached — switched automatically to Lite-Quota Mode (Local Whisper + Gemini Flash-Lite)."
            if is_quota
            else "Cloud unreachable — switched automatically to Offline mode."
        )
        self.cb.on_tool_event(
            "engine_failover",
            {"from": "cloud", "to": "offline"},
            {"status": "done", "message": msg},
        )
        self._switch_to("offline", failed_over=True)

    # ── local wake-word standby (0 cloud bytes while asleep!) ─────────────
    def _enter_wake_standby(self) -> None:
        with self._lock:
            old = self._active
            self._active = None
            self._active_kind = "wake_standby"
        if old is not None:
            old.stop()
        if self._stop_flag.is_set():
            return
        self._wake_seg.reset()

        def _init_standby() -> None:
            try:
                self._wake_stt.ensure_loaded(
                    on_progress=lambda m: self.cb.on_status("connecting", m)
                )
                with self._lock:
                    if self._active_kind != "wake_standby" or self._stop_flag.is_set():
                        return
                    self._wake_mic = Microphone(
                        on_chunk=self._on_standby_chunk, device=self.settings.input_device
                    )
                    self._wake_mic.start()
                self.cb.on_status("muted", f"Sleeping · Say 'Hey {self.settings.assistant_name}'")
            except Exception as e:
                log.warning("Wake standby init failed (%s), starting active backend", e)
                self._start_preferred_backend()

        threading.Thread(target=_init_standby, name="walcom-wake-init", daemon=True).start()

    def _stop_wake_standby(self) -> None:
        if self._wake_mic is not None:
            self._wake_mic.stop()
            self._wake_mic = None

    def _on_standby_chunk(self, pcm: bytes, level: float) -> None:
        self.cb.on_levels(level * 0.4, 0.0)
        utt = self._wake_seg.feed(pcm, level)
        if utt is not None:
            threading.Thread(target=self._check_standby_wake, args=(utt,), daemon=True).start()

    def _check_standby_wake(self, pcm: bytes) -> None:
        try:
            txt, _lang = self._wake_stt.transcribe_pcm(pcm)
        except Exception:
            return
        woke, trailing = match_wake_phrase(txt, self.settings.assistant_name)
        if woke:
            self._wake_from_standby(trailing)

    def _wake_from_standby(self, trailing_command: str) -> None:
        self._last_interaction = time.monotonic()
        self._start_preferred_backend()
        if trailing_command.strip():
            # Give the newly awakened backend a moment to connect, then send trailing text
            def _deliver() -> None:
                time.sleep(1.2)
                self.send_text(trailing_command)

            threading.Thread(target=_deliver, daemon=True).start()

    # ── background supervisor (auto-sleep & cloud recovery) ───────────────
    def _supervisor_loop(self) -> None:
        last_probe = time.monotonic()
        while not self._stop_flag.is_set():
            time.sleep(2.0)
            if self._stop_flag.is_set():
                break

            now = time.monotonic()
            with self._lock:
                kind = self._active_kind
                failed_over = self._failed_over

            # 1. Auto-sleep for active cloud session when wake word is enabled
            if (
                kind == "cloud"
                and self.settings.wake_word_enabled
                and self.settings.mic_mode != "ptt"
                and not DICTATION.enabled
                and (now - self._last_interaction) > max(30, self.settings.wake_sleep_seconds)
            ):
                self._enter_wake_standby()
                continue

            # 2. Periodic cloud recovery probe when failed over to offline in hybrid mode
            if (
                kind == "offline"
                and failed_over
                and self.settings.engine_mode in ("hybrid", "cloud")
                and self.settings.api_key
                and now >= self._quota_cooldown_until
                and (now - last_probe) >= self.RECOVERY_CHECK_SECONDS
                and (now - self._last_interaction) >= 8.0
            ):
                last_probe = now
                if is_cloud_reachable():
                    log.info("Cloud reachable again -> restoring Gemini Live session")
                    self.cb.on_tool_event(
                        "engine_recovery",
                        {"from": "offline", "to": "cloud"},
                        {"status": "done", "message": "Internet restored — switched back to Gemini Live."},
                    )
                    self._switch_to("cloud", failed_over=False)
