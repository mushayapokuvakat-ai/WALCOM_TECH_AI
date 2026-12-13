"""Settings dialog for WALCOM v2.0 (Pure Monochrome White-on-Black, Zero Icons/Emojis)."""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import secrets
from ..email_client import infer_mail_servers
from ..engine.audio_io import list_devices
from ..engine.local_speech import download_piper_voice, find_cached_piper_voice
from ..engine.native_brain import (
    DEFAULT_CORE_GGUF_URL,
    ensure_llama_server_binary,
    ensure_walcom_core_gguf,
    import_local_gguf,
    resolve_active_gguf_path,
)
from ..engine.ollama_client import (
    DEFAULT_OLLAMA_URL,
    RECOMMENDED_CPU_MODEL,
    probe_local_llm,
)
from ..packs import LANGUAGES, PACKS
from ..settings import (
    DEFAULT_BRIEFING_SECTORS,
    DEFAULT_MODEL,
    FALLBACK_MODELS,
    VOICES,
    WHISPER_MODELS,
    Settings,
)
from ..startup import set_autostart

ENGINE_MODES = [
    ("walcom_core", "WALCOM-CORE NATIVE BRAIN (SELF-OWNED .GGUF — ZERO API KEY / ZERO LIMITS)"),
    ("hybrid", "HYBRID: CLOUD + AUTOMATIC LITE/LOCAL FALLBACK"),
    ("lite_cloud", "LITE-QUOTA CLOUD (LOCAL WHISPER + GEMINI FLASH-LITE — 1,000+ TURNS/DAY)"),
    ("cloud", "CLOUD LIVE AUDIO (GEMINI LIVE WEBSOCKET)"),
    ("offline", "OFFLINE ONLY (EXTERNAL OLLAMA SERVER)"),
]

MIC_MODES = [
    ("always", "ALWAYS LISTENING (CTRL+SPACE MUTES/UNMUTES)"),
    ("ptt", "PUSH-TO-TALK (HOLD CTRL+SPACE OR TALK BUTTON)"),
    ("toggle", "TOGGLE (PRESS CTRL+SPACE TO OPEN/CLOSE MIC)"),
]

EMAIL_PROVIDERS = [
    ("imap", "IMAP / SMTP (GMAIL, OUTLOOK/365, YAHOO, CORPORATE)"),
    ("outlook_desktop", "CLASSIC MICROSOFT OUTLOOK DESKTOP (LOCAL MAPI)"),
]

CPU_OLLAMA_PRESETS = [
    "qwen2.5:3b",
    "qwen3:4b",
    "llama3.2:3b",
    "gemma3:4b",
]


class _DialogSignals(QObject):
    probe_done = Signal(bool, str)
    voice_done = Signal(bool, str)
    core_progress = Signal(str)
    core_done = Signal(bool, str)


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self._sig = _DialogSignals()
        self._sig.probe_done.connect(self._on_probe_done)
        self._sig.voice_done.connect(self._on_voice_done)
        self._sig.core_progress.connect(self._on_core_progress)
        self._sig.core_done.connect(self._on_core_done)

        self.setWindowTitle("WALCOM — SETTINGS")
        self.setMinimumSize(580, 420)
        self.setModal(True)

        screen = QGuiApplication.primaryScreen()
        avail_h = screen.availableGeometry().height() if screen else 768
        target_h = min(560, max(420, int(avail_h * 0.80)))
        self.resize(620, target_h)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 12)
        root.setSpacing(8)

        # Pinned top bar with instant SAVE SETTINGS button (visible immediately without scrolling)
        top_bar = QHBoxLayout()
        hdr_lbl = QLabel("SYSTEM SETTINGS")
        hdr_lbl.setStyleSheet("font-size: 13px; font-weight: 800; letter-spacing: 1.2px; color: #ffffff;")
        top_cancel_btn = QPushButton("CANCEL")
        top_cancel_btn.clicked.connect(self.reject)
        top_save_btn = QPushButton("SAVE SETTINGS")
        top_save_btn.setObjectName("sendBtn")
        top_save_btn.clicked.connect(self._save_and_accept)
        top_bar.addWidget(hdr_lbl)
        top_bar.addStretch(1)
        top_bar.addWidget(top_cancel_btn)
        top_bar.addWidget(top_save_btn)
        root.addLayout(top_bar)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        self._build_engine_tab()
        self._build_briefing_email_tab()
        self._build_gestures_remote_policy_tab()

        # Pinned bottom action bar (always stays inside window above taskbar)
        foot_bar = QHBoxLayout()
        scroll_hint = QLabel("SCROLL INSIDE EACH TAB FOR MORE OPTIONS")
        scroll_hint.setStyleSheet("font-size: 10px; color: #737373; letter-spacing: 0.5px;")
        cancel_btn = QPushButton("CANCEL")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("SAVE SETTINGS")
        save_btn.setObjectName("sendBtn")
        save_btn.setDefault(True)
        save_btn.clicked.connect(self._save_and_accept)
        foot_bar.addWidget(scroll_hint)
        foot_bar.addStretch(1)
        foot_bar.addWidget(cancel_btn)
        foot_bar.addWidget(save_btn)
        root.addLayout(foot_bar)

    def _add_scrollable_tab(self, page: QWidget, title: str) -> None:
        page.setStyleSheet("background-color: #000000;")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidget(page)
        self.tabs.addTab(scroll, title)

    # ── Tab 1: Voice & Engine ─────────────────────────────────────────────
    def _build_engine_tab(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setSpacing(8)

        self.pack_combo = QComboBox()
        for pk_code, pk_meta in PACKS.items():
            self.pack_combo.addItem(pk_meta["title"].upper(), pk_code)
        p_idx = next((i for i, k in enumerate(PACKS) if k == self.settings.active_pack), 0)
        self.pack_combo.setCurrentIndex(p_idx)
        form.addRow("EXPERIENCE PACK:", self.pack_combo)

        self.lang_combo = QComboBox()
        for l_code, l_label in LANGUAGES:
            self.lang_combo.addItem(l_label, l_code)
        l_idx = next((i for i, (c, _) in enumerate(LANGUAGES) if c == self.settings.preferred_language), 0)
        self.lang_combo.setCurrentIndex(l_idx)
        form.addRow("LANGUAGE:", self.lang_combo)

        self.engine_combo = QComboBox()
        for code, label in ENGINE_MODES:
            self.engine_combo.addItem(label, code)
        e_idx = next((i for i, (c, _) in enumerate(ENGINE_MODES) if c == self.settings.engine_mode), 1)
        self.engine_combo.setCurrentIndex(e_idx)
        form.addRow("AI ENGINE:", self.engine_combo)

        # Self-Owned WALCOM-Core Native Brain (Option A Auto-Download + Local/USB .gguf Import)
        active_gguf = resolve_active_gguf_path(self.settings.native_model_path)
        core_btn_row = QHBoxLayout()
        self.dl_core_btn = QPushButton(
            f"READY: {active_gguf.name[:24]}" if active_gguf else "AUTO-DOWNLOAD WALCOM-CORE (~1.9 GB)"
        )
        self.dl_core_btn.clicked.connect(self._download_walcom_core_brain)
        self.import_core_btn = QPushButton("IMPORT .GGUF FILE")
        self.import_core_btn.clicked.connect(self._import_gguf_file)
        core_btn_row.addWidget(self.dl_core_btn, 1)
        core_btn_row.addWidget(self.import_core_btn)
        form.addRow("WALCOM-CORE BRAIN:", core_btn_row)

        self.core_url_edit = QLineEdit(self.settings.native_model_url)
        self.core_url_edit.setPlaceholderText(f"Optional Hugging Face GGUF URL (default: {DEFAULT_CORE_GGUF_URL[:48]}...)")
        form.addRow("WALCOM-CORE URL:", self.core_url_edit)

        self._imported_gguf_path = self.settings.native_model_path
        self.core_status_lbl = QLabel(
            f"ACTIVE LOCAL GGUF: {active_gguf}"
            if active_gguf
            else "NO API KEY NEEDED: Click AUTO-DOWNLOAD WALCOM-CORE once or import your fine-tuned .gguf file."
        )
        self.core_status_lbl.setWordWrap(True)
        self.core_status_lbl.setStyleSheet("font-size: 11px; color: #a3a3a3;")
        form.addRow("", self.core_status_lbl)

        # Only populate api_key_edit with user's own DPAPI key (never expose bundled EXE fallback key in UI!)
        user_own_key = secrets.unprotect(self.settings.api_key_token)
        has_system_fallback = bool(self.settings.api_key) and not bool(user_own_key)
        key_row = QHBoxLayout()
        self.api_key_edit = QLineEdit(user_own_key)
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText(
            "PRE-CONFIGURED SYSTEM KEY ACTIVE (OPTIONAL OVERRIDE)"
            if has_system_fallback
            else "Paste Gemini API key (AIza...)"
        )
        self.show_key_btn = QPushButton("SHOW")
        self.show_key_btn.setCheckable(True)
        self.show_key_btn.setFixedWidth(68)
        self.show_key_btn.toggled.connect(self._toggle_key_visibility)
        key_row.addWidget(self.api_key_edit, 1)
        key_row.addWidget(self.show_key_btn)
        form.addRow("GEMINI API KEY:", key_row)

        self.assistant_edit = QLineEdit(self.settings.assistant_name or "WALCOM")
        form.addRow("ASSISTANT NAME:", self.assistant_edit)

        self.user_edit = QLineEdit(self.settings.user_name)
        self.user_edit.setPlaceholderText("Optional")
        form.addRow("YOUR NAME:", self.user_edit)

        self.voice_combo = QComboBox()
        self.voice_combo.addItems(VOICES)
        if self.settings.voice in VOICES:
            self.voice_combo.setCurrentText(self.settings.voice)
        form.addRow("CLOUD VOICE:", self.voice_combo)

        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        models = list(dict.fromkeys([self.settings.model, DEFAULT_MODEL, *FALLBACK_MODELS]))
        self.model_combo.addItems([m for m in models if m])
        self.model_combo.setCurrentText(self.settings.model or DEFAULT_MODEL)
        form.addRow("CLOUD MODEL:", self.model_combo)

        self.ollama_url_edit = QLineEdit(self.settings.ollama_url or DEFAULT_OLLAMA_URL)
        form.addRow("OFFLINE SERVER URL:", self.ollama_url_edit)

        ollama_row = QHBoxLayout()
        self.ollama_model_combo = QComboBox()
        self.ollama_model_combo.setEditable(True)
        presets = list(dict.fromkeys([self.settings.ollama_model, RECOMMENDED_CPU_MODEL, *CPU_OLLAMA_PRESETS]))
        self.ollama_model_combo.addItems([m for m in presets if m])
        self.ollama_model_combo.setCurrentText(self.settings.ollama_model or RECOMMENDED_CPU_MODEL)
        self.test_ollama_btn = QPushButton("TEST BRAIN")
        self.test_ollama_btn.setFixedWidth(104)
        self.test_ollama_btn.clicked.connect(self._run_ollama_probe)
        ollama_row.addWidget(self.ollama_model_combo, 1)
        ollama_row.addWidget(self.test_ollama_btn)
        form.addRow("OFFLINE MODEL:", ollama_row)

        self.probe_lbl = QLabel(
            "16 GB RAM CPU: install Ollama (ollama.com) and run: ollama pull qwen2.5:3b"
        )
        self.probe_lbl.setWordWrap(True)
        self.probe_lbl.setStyleSheet("font-size: 11px; color: #a3a3a3;")
        form.addRow("", self.probe_lbl)

        speech_row = QHBoxLayout()
        self.whisper_combo = QComboBox()
        for w_size in WHISPER_MODELS:
            tag = " (RECOMMENDED)" if w_size == "base" else ""
            self.whisper_combo.addItem(f"WHISPER {w_size.upper()}{tag}", w_size)
        w_idx = next((i for i, w in enumerate(WHISPER_MODELS) if w == self.settings.whisper_model), 1)
        self.whisper_combo.setCurrentIndex(w_idx)

        cached_voice = find_cached_piper_voice("en")
        self.dl_voice_btn = QPushButton(
            "NEURAL VOICE READY" if cached_voice else "DOWNLOAD NEURAL VOICE (60 MB)"
        )
        self.dl_voice_btn.setEnabled(cached_voice is None)
        self.dl_voice_btn.clicked.connect(self._download_neural_voice)
        speech_row.addWidget(self.whisper_combo, 1)
        speech_row.addWidget(self.dl_voice_btn)
        form.addRow("OFFLINE SPEECH:", speech_row)

        self.mic_mode_combo = QComboBox()
        for code, label in MIC_MODES:
            self.mic_mode_combo.addItem(label, code)
        idx = next((i for i, (c, _) in enumerate(MIC_MODES) if c == self.settings.mic_mode), 0)
        self.mic_mode_combo.setCurrentIndex(idx)
        form.addRow("MICROPHONE MODE:", self.mic_mode_combo)

        self.in_dev_combo = QComboBox()
        self.in_dev_combo.addItem("SYSTEM DEFAULT", "")
        for name in list_devices("input"):
            self.in_dev_combo.addItem(name, name)
        if self.settings.input_device:
            i = self.in_dev_combo.findData(self.settings.input_device)
            if i >= 0:
                self.in_dev_combo.setCurrentIndex(i)
        form.addRow("MICROPHONE:", self.in_dev_combo)

        self.out_dev_combo = QComboBox()
        self.out_dev_combo.addItem("SYSTEM DEFAULT", "")
        for name in list_devices("output"):
            self.out_dev_combo.addItem(name, name)
        if self.settings.output_device:
            i = self.out_dev_combo.findData(self.settings.output_device)
            if i >= 0:
                self.out_dev_combo.setCurrentIndex(i)
        form.addRow("SPEAKERS:", self.out_dev_combo)

        lay.addLayout(form)

        self.wake_chk = QCheckBox('ENABLE LOCAL "HEY WALCOM" WAKE WORD')
        self.wake_chk.setChecked(self.settings.wake_word_enabled)
        lay.addWidget(self.wake_chk)

        self.top_chk = QCheckBox("KEEP WALCOM WINDOW ALWAYS ON TOP")
        self.top_chk.setChecked(self.settings.always_on_top)
        lay.addWidget(self.top_chk)

        self.barge_chk = QCheckBox("ALLOW INTERRUPTING WHILE WALCOM SPEAKS")
        self.barge_chk.setChecked(self.settings.barge_in)
        lay.addWidget(self.barge_chk)

        self.confirm_voice_chk = QCheckBox("READ SAFETY CONFIRMATIONS ALOUD")
        self.confirm_voice_chk.setChecked(self.settings.speak_confirmations)
        lay.addWidget(self.confirm_voice_chk)

        self.search_chk = QCheckBox("ENABLE GOOGLE SEARCH FOR LIVE FACTS & NEWS")
        self.search_chk.setChecked(self.settings.google_search)
        lay.addWidget(self.search_chk)

        lay.addStretch(1)
        self._add_scrollable_tab(page, "VOICE && ENGINE")

    # ── Tab 2: Startup Briefing & Strict Opt-In Email ─────────────────────
    def _build_briefing_email_tab(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(10)

        self.brief_wake_chk = QCheckBox(
            "RUN SECTOR NEWS & EMAIL BRIEFING AUTOMATICALLY ON STARTUP / LAPTOP WAKE"
        )
        self.brief_wake_chk.setChecked(self.settings.briefing_on_wake)
        lay.addWidget(self.brief_wake_chk)

        b_form = QFormLayout()
        self.brief_country_edit = QLineEdit(self.settings.briefing_country or "Zimbabwe")
        b_form.addRow("PRIMARY COUNTRY FOCUS:", self.brief_country_edit)

        self.brief_cooldown_spin = QSpinBox()
        self.brief_cooldown_spin.setRange(1, 24)
        self.brief_cooldown_spin.setValue(int(self.settings.briefing_cooldown_hours or 4))
        self.brief_cooldown_spin.setSuffix(" HOURS")
        b_form.addRow("WAKE BRIEFING COOLDOWN:", self.brief_cooldown_spin)
        lay.addLayout(b_form)

        sec_row = QHBoxLayout()
        active_secs = {s.lower() for s in (self.settings.briefing_sectors or DEFAULT_BRIEFING_SECTORS)}
        self._sector_checks: dict[str, QCheckBox] = {}
        for sec in DEFAULT_BRIEFING_SECTORS:
            cb = QCheckBox(sec.upper())
            cb.setChecked(sec in active_secs)
            self._sector_checks[sec] = cb
            sec_row.addWidget(cb)
        lay.addLayout(sec_row)

        sep = QLabel("STRICT OPT-IN EMAIL ACCESS (PRIVACY GATE — OFF BY DEFAULT):")
        sep.setStyleSheet("font-size: 12px; font-weight: 700; color: #ffffff; margin-top: 8px;")
        lay.addWidget(sep)

        self.email_consent_chk = QCheckBox(
            "ALLOW WALCOM TO READ MY EMAILS AND COMPILE REPLIES / FORWARDS (OPT-IN)"
        )
        self.email_consent_chk.setChecked(self.settings.email_access_consent)
        lay.addWidget(self.email_consent_chk)

        e_form = QFormLayout()
        self.email_prov_combo = QComboBox()
        for code, label in EMAIL_PROVIDERS:
            self.email_prov_combo.addItem(label, code)
        ep_idx = next((i for i, (c, _) in enumerate(EMAIL_PROVIDERS) if c == self.settings.email_provider), 0)
        self.email_prov_combo.setCurrentIndex(ep_idx)
        e_form.addRow("EMAIL PROVIDER:", self.email_prov_combo)

        self.email_addr_edit = QLineEdit(self.settings.email_address)
        self.email_addr_edit.setPlaceholderText("name@gmail.com / name@company.co.zw")
        self.email_addr_edit.editingFinished.connect(self._auto_fill_mail_hosts)
        e_form.addRow("EMAIL ADDRESS:", self.email_addr_edit)

        self.email_pwd_edit = QLineEdit(self.settings.email_password)
        self.email_pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.email_pwd_edit.setPlaceholderText("App Password (encrypted locally with Windows DPAPI)")
        e_form.addRow("APP PASSWORD:", self.email_pwd_edit)

        imap_row = QHBoxLayout()
        self.imap_host_edit = QLineEdit(self.settings.email_imap_host or "imap.gmail.com")
        self.imap_port_spin = QSpinBox()
        self.imap_port_spin.setRange(1, 65535)
        self.imap_port_spin.setValue(int(self.settings.email_imap_port or 993))
        imap_row.addWidget(self.imap_host_edit, 1)
        imap_row.addWidget(self.imap_port_spin)
        e_form.addRow("IMAP HOST / PORT:", imap_row)

        smtp_row = QHBoxLayout()
        self.smtp_host_edit = QLineEdit(self.settings.email_smtp_host or "smtp.gmail.com")
        self.smtp_port_spin = QSpinBox()
        self.smtp_port_spin.setRange(1, 65535)
        self.smtp_port_spin.setValue(int(self.settings.email_smtp_port or 465))
        smtp_row.addWidget(self.smtp_host_edit, 1)
        smtp_row.addWidget(self.smtp_port_spin)
        e_form.addRow("SMTP HOST / PORT:", smtp_row)
        lay.addLayout(e_form)

        lay.addStretch(1)
        self._add_scrollable_tab(page, "BRIEFING && EMAIL")

    # ── Tab 3: Gestures, Anywhere Remote & Institutional Policy ───────────
    def _build_gestures_remote_policy_tab(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(9)

        self.cam_gesture_chk = QCheckBox(
            "ENABLE TOUCHLESS WEBCAM HAND GESTURES (LOCAL CPU: PALM = MUTE, SWIPE = NEXT/PREV TOPIC)"
        )
        self.cam_gesture_chk.setChecked(self.settings.webcam_gestures_enabled)
        lay.addWidget(self.cam_gesture_chk)

        self.remote_auto_chk = QCheckBox("START LOCAL WI-FI REMOTE SERVER AUTOMATICALLY ON LAUNCH")
        self.remote_auto_chk.setChecked(self.settings.remote_dashboard_enabled)
        lay.addWidget(self.remote_auto_chk)

        self.tunnel_auto_chk = QCheckBox(
            "START ENCRYPTED INTERNET HTTPS TUNNEL AUTOMATICALLY (CONTROL LAPTOP ONLINE FROM ANYWHERE)"
        )
        self.tunnel_auto_chk.setChecked(self.settings.remote_internet_tunnel)
        lay.addWidget(self.tunnel_auto_chk)

        r_form = QFormLayout()
        self.tg_token_edit = QLineEdit(self.settings.telegram_bot_token)
        self.tg_token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.tg_token_edit.setPlaceholderText("Optional BotFather token (DPAPI encrypted)")
        r_form.addRow("TELEGRAM BOT TOKEN:", self.tg_token_edit)

        self.tg_chat_edit = QLineEdit(self.settings.telegram_allowed_chat_id)
        self.tg_chat_edit.setPlaceholderText("Optional owner numeric Telegram Chat ID")
        r_form.addRow("TELEGRAM OWNER CHAT ID:", self.tg_chat_edit)

        kb_row = QHBoxLayout()
        self.kb_folder_edit = QLineEdit(self.settings.company_kb_folder)
        self.kb_folder_edit.setPlaceholderText("Local folder of company SOP PDFs / Word manuals")
        kb_btn = QPushButton("BROWSE")
        kb_btn.clicked.connect(self._browse_kb_folder)
        kb_row.addWidget(self.kb_folder_edit, 1)
        kb_row.addWidget(kb_btn)
        r_form.addRow("COMPANY SOP FOLDER:", kb_row)
        lay.addLayout(r_form)

        self.guided_chk = QCheckBox(
            "GUIDED LEARNING / SCHOOL ANTI-CHEATING MODE (SOCRATIC COACHING; NO FULL HOMEWORK GENERATION)"
        )
        self.guided_chk.setChecked(self.settings.guided_learning_only)
        lay.addWidget(self.guided_chk)

        self.policy_chk = QCheckBox("SAFETY POLICY LOCK: BLOCK PC SHUTDOWN, RESTART, AND SIGN-OUT")
        self.policy_chk.setChecked(self.settings.policy_lock_critical)
        lay.addWidget(self.policy_chk)

        self.boot_chk = QCheckBox("START WALCOM AUTOMATICALLY WHEN WINDOWS SIGNS IN")
        self.boot_chk.setChecked(self.settings.start_on_boot)
        lay.addWidget(self.boot_chk)

        self.tray_chk = QCheckBox("KEEP RUNNING IN WINDOWS SYSTEM TRAY WHEN WINDOW IS CLOSED")
        self.tray_chk.setChecked(self.settings.minimize_to_tray)
        lay.addWidget(self.tray_chk)

        self.crash_chk = QCheckBox("SAVE SCRUBBED LOCAL CRASH DIAGNOSTICS (OPT-IN)")
        self.crash_chk.setChecked(self.settings.crash_reports_opt_in)
        lay.addWidget(self.crash_chk)

        lay.addStretch(1)
        self._add_scrollable_tab(page, "GESTURES && POLICY")

    # ── Helpers ───────────────────────────────────────────────────────────
    def _auto_fill_mail_hosts(self) -> None:
        inferred = infer_mail_servers(self.email_addr_edit.text())
        if inferred:
            ih, ip, sh, sp = inferred
            self.imap_host_edit.setText(ih)
            self.imap_port_spin.setValue(ip)
            self.smtp_host_edit.setText(sh)
            self.smtp_port_spin.setValue(sp)

    def _browse_kb_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "SELECT COMPANY / SCHOOL SOP MANUALS FOLDER")
        if d:
            self.kb_folder_edit.setText(d)

    def _toggle_key_visibility(self, checked: bool) -> None:
        self.api_key_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.show_key_btn.setText("HIDE" if checked else "SHOW")

    def _run_ollama_probe(self) -> None:
        self.test_ollama_btn.setEnabled(False)
        self.probe_lbl.setText("TESTING OFFLINE SERVER...")
        url = self.ollama_url_edit.text().strip()
        model = self.ollama_model_combo.currentText().strip()

        def _work() -> None:
            res = probe_local_llm(url, model)
            self._sig.probe_done.emit(res.ok, res.message)

        threading.Thread(target=_work, daemon=True).start()

    def _on_probe_done(self, ok: bool, msg: str) -> None:
        self.test_ollama_btn.setEnabled(True)
        color = "#ffffff" if ok else "#a3a3a3"
        self.probe_lbl.setStyleSheet(f"font-size: 11px; color: {color};")
        self.probe_lbl.setText(msg)

    def _download_neural_voice(self) -> None:
        self.dl_voice_btn.setEnabled(False)
        self.dl_voice_btn.setText("DOWNLOADING...")

        def _work() -> None:
            try:
                p = download_piper_voice("en")
                self._sig.voice_done.emit(True, f"NEURAL VOICE READY ({p.stem})")
            except Exception as e:
                self._sig.voice_done.emit(False, f"DOWNLOAD FAILED: {e}")

        threading.Thread(target=_work, daemon=True).start()

    def _on_voice_done(self, ok: bool, msg: str) -> None:
        if ok:
            self.dl_voice_btn.setText("NEURAL VOICE READY")
        else:
            self.dl_voice_btn.setEnabled(True)
            self.dl_voice_btn.setText("RETRY NEURAL VOICE")
            self.probe_lbl.setText(msg)

    def _download_walcom_core_brain(self) -> None:
        self.dl_core_btn.setEnabled(False)
        self.core_status_lbl.setText("PREPARING EMBEDDED C++ RUNTIME & WALCOM-CORE MODEL...")
        custom_url = self.core_url_edit.text().strip()

        def _work() -> None:
            try:
                ensure_llama_server_binary(on_progress=lambda m: self._sig.core_progress.emit(m))
                gguf = ensure_walcom_core_gguf(
                    model_url=custom_url,
                    custom_path=self._imported_gguf_path,
                    on_progress=lambda m: self._sig.core_progress.emit(m),
                )
                self._sig.core_done.emit(True, str(gguf))
            except Exception as e:
                self._sig.core_done.emit(False, str(e))

        threading.Thread(target=_work, name="walcom-core-dl", daemon=True).start()

    def _on_core_progress(self, msg: str) -> None:
        self.core_status_lbl.setStyleSheet("font-size: 11px; color: #ffffff;")
        self.core_status_lbl.setText(msg)

    def _on_core_done(self, ok: bool, detail: str) -> None:
        self.dl_core_btn.setEnabled(True)
        if ok:
            from pathlib import Path

            p = Path(detail)
            self._imported_gguf_path = str(p)
            self.dl_core_btn.setText(f"READY: {p.name[:24]}")
            self.core_status_lbl.setStyleSheet("font-size: 11px; color: #ffffff; font-weight: 700;")
            self.core_status_lbl.setText(f"WALCOM-CORE READY: {p.name} (SELECT 'WALCOM-CORE NATIVE BRAIN' ABOVE & SAVE)")
            idx = self.engine_combo.findData("walcom_core")
            if idx >= 0:
                self.engine_combo.setCurrentIndex(idx)
        else:
            self.dl_core_btn.setText("RETRY WALCOM-CORE DOWNLOAD")
            self.core_status_lbl.setStyleSheet("font-size: 11px; color: #a3a3a3;")
            self.core_status_lbl.setText(f"DOWNLOAD FAILED: {detail}")

    def _import_gguf_file(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(
            self,
            "SELECT FINE-TUNED WALCOM-CORE .GGUF MODEL",
            "",
            "GGUF Models (*.gguf);;All Files (*.*)",
        )
        if not fp:
            return
        try:
            dest = import_local_gguf(fp)
            self._imported_gguf_path = str(dest)
            self.dl_core_btn.setText(f"READY: {dest.name[:24]}")
            self.core_status_lbl.setStyleSheet("font-size: 11px; color: #ffffff; font-weight: 700;")
            self.core_status_lbl.setText(f"IMPORTED GGUF: {dest.name}")
            idx = self.engine_combo.findData("walcom_core")
            if idx >= 0:
                self.engine_combo.setCurrentIndex(idx)
        except Exception as e:
            self.core_status_lbl.setText(f"IMPORT FAILED: {e}")

    def _save_and_accept(self) -> None:
        s = self.settings
        s.active_pack = str(self.pack_combo.currentData() or "general")
        s.preferred_language = str(self.lang_combo.currentData() or "auto")
        s.engine_mode = str(self.engine_combo.currentData() or "hybrid")
        s.native_model_url = self.core_url_edit.text().strip()
        s.native_model_path = self._imported_gguf_path.strip()
        typed_key = self.api_key_edit.text().strip()
        if typed_key or secrets.unprotect(s.api_key_token):
            s.set_api_key(typed_key)
        s.assistant_name = self.assistant_edit.text().strip() or "WALCOM"
        s.user_name = self.user_edit.text().strip()
        s.voice = self.voice_combo.currentText()
        s.model = self.model_combo.currentText().strip() or DEFAULT_MODEL
        s.ollama_url = self.ollama_url_edit.text().strip() or DEFAULT_OLLAMA_URL
        s.ollama_model = self.ollama_model_combo.currentText().strip() or RECOMMENDED_CPU_MODEL
        s.whisper_model = str(self.whisper_combo.currentData() or "base")
        s.wake_word_enabled = self.wake_chk.isChecked()
        s.mic_mode = str(self.mic_mode_combo.currentData() or "always")
        s.input_device = str(self.in_dev_combo.currentData() or "")
        s.output_device = str(self.out_dev_combo.currentData() or "")
        s.always_on_top = self.top_chk.isChecked()
        s.barge_in = self.barge_chk.isChecked()
        s.speak_confirmations = self.confirm_voice_chk.isChecked()
        s.google_search = self.search_chk.isChecked()

        # Briefing & Email
        s.briefing_on_wake = self.brief_wake_chk.isChecked()
        s.briefing_country = self.brief_country_edit.text().strip() or "Zimbabwe"
        s.briefing_cooldown_hours = int(self.brief_cooldown_spin.value())
        chosen_secs = [k for k, cb in self._sector_checks.items() if cb.isChecked()]
        s.briefing_sectors = chosen_secs or list(DEFAULT_BRIEFING_SECTORS)

        s.email_access_consent = self.email_consent_chk.isChecked()
        s.email_provider = str(self.email_prov_combo.currentData() or "imap")
        s.email_address = self.email_addr_edit.text().strip()
        s.set_email_password(self.email_pwd_edit.text().strip())
        s.email_imap_host = self.imap_host_edit.text().strip() or "imap.gmail.com"
        s.email_imap_port = int(self.imap_port_spin.value())
        s.email_smtp_host = self.smtp_host_edit.text().strip() or "smtp.gmail.com"
        s.email_smtp_port = int(self.smtp_port_spin.value())

        # Gestures, Remote & Policy
        s.webcam_gestures_enabled = self.cam_gesture_chk.isChecked()
        s.remote_dashboard_enabled = self.remote_auto_chk.isChecked()
        s.remote_internet_tunnel = self.tunnel_auto_chk.isChecked()
        s.set_telegram_bot_token(self.tg_token_edit.text().strip())
        s.telegram_allowed_chat_id = self.tg_chat_edit.text().strip()
        s.company_kb_folder = self.kb_folder_edit.text().strip()
        s.guided_learning_only = self.guided_chk.isChecked()
        s.policy_lock_critical = self.policy_chk.isChecked()
        s.start_on_boot = self.boot_chk.isChecked()
        s.minimize_to_tray = self.tray_chk.isChecked()
        s.crash_reports_opt_in = self.crash_chk.isChecked()

        s.save()
        set_autostart(s.start_on_boot)
        self.accept()
