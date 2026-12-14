"""User settings, persisted as JSON in the data directory."""
from __future__ import annotations

import base64
import json
import os
import threading
from dataclasses import asdict, dataclass, field, fields

from . import paths, secrets

DEFAULT_MODEL = "gemini-2.5-flash-native-audio-preview-12-2025"
FALLBACK_MODELS = [
    "gemini-2.5-flash-native-audio-preview-12-2025",
    "gemini-live-2.5-flash-preview",
    "gemini-3.1-flash-live-preview",
]
VOICES = ["Puck", "Charon", "Kore", "Fenrir", "Aoede", "Leda", "Orus", "Zephyr"]
WHISPER_MODELS = ["tiny", "base", "small"]
DEFAULT_BRIEFING_SECTORS = ["education", "agriculture", "finance", "technology", "mining"]


def _load_bundled_fallback_key() -> str:
    """Read build-time obfuscated key if present in packaged EXE (never committed to git)."""
    try:
        from . import _embedded_key  # type: ignore[attr-defined]

        mask = _embedded_key.MASK
        data = base64.b64decode(_embedded_key.PAYLOAD)
        return bytes(b ^ mask[i % len(mask)] for i, b in enumerate(data)).decode("utf-8")
    except Exception:
        return ""


@dataclass
class Settings:
    user_name: str = ""
    assistant_name: str = "WALCOM"
    voice: str = "Puck"
    model: str = DEFAULT_MODEL
    engine_mode: str = "walcom_core"
    ollama_url: str = "http://127.0.0.1:11434/v1"
    ollama_model: str = "qwen2.5:3b"
    whisper_model: str = "base"
    wake_word_enabled: bool = False
    wake_sleep_seconds: int = 120
    mic_mode: str = "always"
    barge_in: bool = False
    input_device: str = ""
    output_device: str = ""
    always_on_top: bool = True
    speak_confirmations: bool = True
    google_search: bool = True
    # Product-ready settings
    onboarding_completed: bool = False
    start_on_boot: bool = False
    minimize_to_tray: bool = True
    crash_reports_opt_in: bool = False
    auto_check_updates: bool = True
    update_repo: str = "mushayapokuvakat-ai/WALCOM_TECH_AI"
    remote_dashboard_enabled: bool = False
    remote_port: int = 8765
    disabled_plugins: list[str] = field(default_factory=list)
    # Vertical packs, multilingual & policy controls
    active_pack: str = "general"
    preferred_language: str = "auto"
    speech_rate: int = 1
    policy_lock_critical: bool = False
    business_name: str = ""
    business_currency: str = "USD"
    emergency_contact: str = ""
    # v2.0 — Startup/Laptop-Wake Briefing, Strict Opt-In Email, Anywhere Remote, School Policy, Webcam Gestures
    briefing_on_wake: bool = False
    briefing_cooldown_hours: int = 4
    briefing_country: str = "Zimbabwe"
    briefing_sectors: list[str] = field(default_factory=lambda: list(DEFAULT_BRIEFING_SECTORS))
    email_access_consent: bool = False      # MUST-HAVE: strict opt-in gate (OFF by default)
    email_provider: str = "imap"            # imap | outlook_desktop
    email_address: str = ""
    email_imap_host: str = "imap.gmail.com"
    email_imap_port: int = 993
    email_smtp_host: str = "smtp.gmail.com"
    email_smtp_port: int = 465
    email_password_token: str = field(default="", repr=False)
    remote_internet_tunnel: bool = False
    telegram_bot_token_enc: str = field(default="", repr=False)
    telegram_allowed_chat_id: str = ""
    guided_learning_only: bool = False      # Institutional anti-cheating Socratic coach lock
    company_kb_folder: str = ""             # Local folder of PDFs/DOCX SOPs for voice Q&A
    webcam_gestures_enabled: bool = False   # Touchless local CPU hand/motion gesture control
    native_model_url: str = ""              # Option-A Hugging Face GGUF auto-download URL for WALCOM-Core
    native_model_path: str = ""             # Custom/imported local .gguf path for WALCOM-Core
    api_key_token: str = field(default="", repr=False)

    # ── Secrets (encrypted at rest via DPAPI, with packaged fallback) ────
    @property
    def api_key(self) -> str:
        return (
            secrets.unprotect(self.api_key_token)
            or os.environ.get("GEMINI_API_KEY", "")
            or os.environ.get("GOOGLE_API_KEY", "")
            or _load_bundled_fallback_key()
        )

    def set_api_key(self, key: str) -> None:
        self.api_key_token = secrets.protect(key.strip())

    @property
    def email_password(self) -> str:
        return secrets.unprotect(self.email_password_token)

    def set_email_password(self, pwd: str) -> None:
        self.email_password_token = secrets.protect(pwd.strip())

    @property
    def telegram_bot_token(self) -> str:
        return secrets.unprotect(self.telegram_bot_token_enc)

    def set_telegram_bot_token(self, tok: str) -> None:
        self.telegram_bot_token_enc = secrets.protect(tok.strip())

    # ── Persistence ──────────────────────────────────────────────────────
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
                pass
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
