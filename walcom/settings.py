"""User settings, persisted as JSON in the data directory."""
from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, dataclass, field, fields

from . import paths, secrets

DEFAULT_MODEL = "gemini-3.1-flash-live-preview"
# Tried in order if the chosen model is unavailable for this key.
FALLBACK_MODELS = [
    "gemini-3.1-flash-live-preview",
    "gemini-2.5-flash-native-audio-preview-12-2025",
    "gemini-live-2.5-flash-preview",
]
VOICES = ["Puck", "Charon", "Kore", "Fenrir", "Aoede", "Leda", "Orus", "Zephyr"]
WHISPER_MODELS = ["tiny", "base", "small"]


@dataclass
class Settings:
    user_name: str = ""
    assistant_name: str = "WALCOM"
    voice: str = "Puck"
    model: str = DEFAULT_MODEL
    # "hybrid" = Gemini Live cloud with automatic fallback to Offline engine
    # "cloud"  = Gemini Live cloud only
    # "offline"= 100% local (Whisper + Ollama/reflex + Piper/SAPI)
    engine_mode: str = "hybrid"
    ollama_url: str = "http://127.0.0.1:11434/v1"
    ollama_model: str = "qwen2.5:3b"
    whisper_model: str = "base"
    wake_word_enabled: bool = False
    wake_sleep_seconds: int = 120
    # "always" = mic streams continuously (server/VAD detects speech)
    # "ptt"    = hold Ctrl+Space or Talk button
    # "toggle" = press Ctrl+Space to open/close mic
    mic_mode: str = "always"
    barge_in: bool = False          # let the user interrupt while WALCOM speaks (headphones)
    input_device: str = ""          # "" = system default
    output_device: str = ""
    always_on_top: bool = True
    speak_confirmations: bool = True
    google_search: bool = True
    # Phase 5 — Product-ready settings
    onboarding_completed: bool = False
    start_on_boot: bool = False
    minimize_to_tray: bool = True
    crash_reports_opt_in: bool = False  # strict privacy by default
    auto_check_updates: bool = True
    update_repo: str = ""               # optional "owner/repo" for GitHub Releases check
    remote_dashboard_enabled: bool = False
    remote_port: int = 8765
    disabled_plugins: list[str] = field(default_factory=list)
    # Phase 6 — Vertical packs, multilingual & policy controls
    active_pack: str = "general"        # general | accessibility | elder_care | business
    preferred_language: str = "auto"    # auto | en | zu | xh | af | st | tn | nso | sw | fr | pt | es | ar
    speech_rate: int = 1                # -3 (slow/clear) .. +4 (fast) for local SAPI speech
    policy_lock_critical: bool = False  # Care / School mode: block shutdown, restart, sign_out
    business_name: str = ""
    business_currency: str = "USD"
    emergency_contact: str = ""
    api_key_token: str = field(default="", repr=False)

    # ── API key (encrypted at rest) ──────────────────────────────────────
    @property
    def api_key(self) -> str:
        return secrets.unprotect(self.api_key_token) or os.environ.get("GEMINI_API_KEY", "") \
            or os.environ.get("GOOGLE_API_KEY", "")

    def set_api_key(self, key: str) -> None:
        self.api_key_token = secrets.protect(key.strip())

    # ── persistence ──────────────────────────────────────────────────────
    _lock = threading.Lock()

    @classmethod
    def load(cls) -> "Settings":
        path = paths.settings_file()
        if not path.exists():
            from pathlib import Path
            seed = Path(__file__).resolve().parent.parent / ".local_data" / "settings.json"
            if seed.exists():
                path = seed
        s = cls()
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                known = {f.name for f in fields(cls)}
                for k, v in raw.items():
                    if k in known:
                        setattr(s, k, v)
            except Exception:
                pass  # corrupt file -> defaults; it is rewritten on next save
        return s

    def save(self) -> None:
        with self._lock:
            path = paths.settings_file()
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
            os.replace(tmp, path)

    def model_candidates(self) -> list[str]:
        out = [self.model] + FALLBACK_MODELS
        seen: set[str] = set()
        return [m for m in out if m and not (m in seen or seen.add(m))]
