"""Settings dialog for WALCOM (Cloud, Hybrid, Offline & Wake Word)."""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from ..engine.audio_io import list_devices
from ..engine.local_speech import download_piper_voice, find_cached_piper_voice
from ..engine.ollama_client import (
    DEFAULT_OLLAMA_URL,
    RECOMMENDED_CPU_MODEL,
    probe_local_llm,
)
from ..packs import LANGUAGES, PACKS
from ..startup import set_autostart
from ..settings import (
    DEFAULT_MODEL,
    FALLBACK_MODELS,
    VOICES,
    WHISPER_MODELS,
    Settings,
)

ENGINE_MODES = [
    ("hybrid", "Hybrid: Gemini Cloud + Automatic Offline Fallback (Recommended)"),
    ("cloud", "Cloud only (Gemini Live)"),
    ("offline", "Offline only (100% Local — Whisper + Ollama + Piper/SAPI)"),
]

MIC_MODES = [
    ("always", "Always listening (Ctrl+Space mutes/unmutes)"),
    ("ptt", "Push-to-talk (hold Ctrl+Space or Talk button)"),
    ("toggle", "Toggle (press Ctrl+Space to open/close mic)"),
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


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self._sig = _DialogSignals()
        self._sig.probe_done.connect(self._on_probe_done)
        self._sig.voice_done.connect(self._on_voice_done)

        self.setWindowTitle("WALCOM — Settings")
        self.setMinimumWidth(520)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setSpacing(10)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setSpacing(9)

        # Vertical Pack & Language
        self.pack_combo = QComboBox()
        for pk_code, pk_meta in PACKS.items():
            self.pack_combo.addItem(pk_meta["title"], pk_code)
        p_idx = next((i for i, k in enumerate(PACKS) if k == settings.active_pack), 0)
        self.pack_combo.setCurrentIndex(p_idx)
        form.addRow("Experience Pack:", self.pack_combo)

        self.lang_combo = QComboBox()
        for l_code, l_label in LANGUAGES:
            self.lang_combo.addItem(l_label, l_code)
        l_idx = next((i for i, (c, _) in enumerate(LANGUAGES) if c == settings.preferred_language), 0)
        self.lang_combo.setCurrentIndex(l_idx)
        form.addRow("Language:", self.lang_combo)

        # Engine Mode
        self.engine_combo = QComboBox()
        for code, label in ENGINE_MODES:
            self.engine_combo.addItem(label, code)
        e_idx = next((i for i, (c, _) in enumerate(ENGINE_MODES) if c == settings.engine_mode), 0)
        self.engine_combo.setCurrentIndex(e_idx)
        form.addRow("AI Engine:", self.engine_combo)

        # API Key row
        key_row = QHBoxLayout()
        self.api_key_edit = QLineEdit(settings.api_key)
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("Paste your Gemini API key (AIza...)")
        self.show_key_btn = QPushButton("Show")
        self.show_key_btn.setCheckable(True)
        self.show_key_btn.setFixedWidth(64)
        self.show_key_btn.toggled.connect(self._toggle_key_visibility)
        key_row.addWidget(self.api_key_edit, 1)
        key_row.addWidget(self.show_key_btn)
        form.addRow("Gemini API Key:", key_row)

        key_hint = QLabel(
            '<a style="color:#60a5fa;" href="https://aistudio.google.com/apikey">'
            "Get a free Gemini API key</a> · Encrypted locally with Windows DPAPI"
        )
        key_hint.setOpenExternalLinks(True)
        key_hint.setStyleSheet("font-size: 11px; color: #94a3b8;")
        form.addRow("", key_hint)

        # Identity & Cloud Voice
        self.assistant_edit = QLineEdit(settings.assistant_name or "WALCOM")
        form.addRow("Assistant name:", self.assistant_edit)

        self.user_edit = QLineEdit(settings.user_name)
        self.user_edit.setPlaceholderText("Optional — how WALCOM greets you")
        form.addRow("Your name:", self.user_edit)

        self.voice_combo = QComboBox()
        self.voice_combo.addItems(VOICES)
        if settings.voice in VOICES:
            self.voice_combo.setCurrentText(settings.voice)
        form.addRow("Cloud voice:", self.voice_combo)

        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        models = list(dict.fromkeys([settings.model, DEFAULT_MODEL, *FALLBACK_MODELS]))
        self.model_combo.addItems([m for m in models if m])
        self.model_combo.setCurrentText(settings.model or DEFAULT_MODEL)
        form.addRow("Cloud model:", self.model_combo)

        # Offline LLM (Ollama) — tuned for 16 GB RAM CPU-only
        self.ollama_url_edit = QLineEdit(settings.ollama_url or DEFAULT_OLLAMA_URL)
        form.addRow("Offline server URL:", self.ollama_url_edit)

        ollama_row = QHBoxLayout()
        self.ollama_model_combo = QComboBox()
        self.ollama_model_combo.setEditable(True)
        presets = list(dict.fromkeys([settings.ollama_model, RECOMMENDED_CPU_MODEL, *CPU_OLLAMA_PRESETS]))
        self.ollama_model_combo.addItems([m for m in presets if m])
        self.ollama_model_combo.setCurrentText(settings.ollama_model or RECOMMENDED_CPU_MODEL)
        self.test_ollama_btn = QPushButton("Test Brain")
        self.test_ollama_btn.setFixedWidth(96)
        self.test_ollama_btn.clicked.connect(self._run_ollama_probe)
        ollama_row.addWidget(self.ollama_model_combo, 1)
        ollama_row.addWidget(self.test_ollama_btn)
        form.addRow("Offline model (CPU):", ollama_row)

        self.probe_lbl = QLabel(
            "16 GB RAM CPU tip: install <a style='color:#60a5fa;' href='https://ollama.com'>Ollama</a> "
            "and run <code>ollama pull qwen2.5:3b</code> (~1.9 GB)."
        )
        self.probe_lbl.setOpenExternalLinks(True)
        self.probe_lbl.setWordWrap(True)
        self.probe_lbl.setStyleSheet("font-size: 11px; color: #94a3b8;")
        form.addRow("", self.probe_lbl)

        # Offline Speech (Whisper + Piper)
        speech_row = QHBoxLayout()
        self.whisper_combo = QComboBox()
        for w_size in WHISPER_MODELS:
            tag = " (Recommended)" if w_size == "base" else ""
            self.whisper_combo.addItem(f"Whisper {w_size}{tag}", w_size)
        w_idx = next((i for i, w in enumerate(WHISPER_MODELS) if w == settings.whisper_model), 1)
        self.whisper_combo.setCurrentIndex(w_idx)

        cached_voice = find_cached_piper_voice("en")
        self.dl_voice_btn = QPushButton(
            "✓ Neural Voice Ready" if cached_voice else "Download Neural Voice (~60 MB)"
        )
        self.dl_voice_btn.setEnabled(cached_voice is None)
        self.dl_voice_btn.clicked.connect(self._download_neural_voice)
        speech_row.addWidget(self.whisper_combo, 1)
        speech_row.addWidget(self.dl_voice_btn)
        form.addRow("Offline speech:", speech_row)

        # Microphone & Audio devices
        self.mic_mode_combo = QComboBox()
        for code, label in MIC_MODES:
            self.mic_mode_combo.addItem(label, code)
        idx = next((i for i, (c, _) in enumerate(MIC_MODES) if c == settings.mic_mode), 0)
        self.mic_mode_combo.setCurrentIndex(idx)
        form.addRow("Microphone mode:", self.mic_mode_combo)

        self.in_dev_combo = QComboBox()
        self.in_dev_combo.addItem("System default", "")
        for name in list_devices("input"):
            self.in_dev_combo.addItem(name, name)
        if settings.input_device:
            i = self.in_dev_combo.findData(settings.input_device)
            if i >= 0:
                self.in_dev_combo.setCurrentIndex(i)
        form.addRow("Microphone:", self.in_dev_combo)

        self.out_dev_combo = QComboBox()
        self.out_dev_combo.addItem("System default", "")
        for name in list_devices("output"):
            self.out_dev_combo.addItem(name, name)
        if settings.output_device:
            i = self.out_dev_combo.findData(settings.output_device)
            if i >= 0:
                self.out_dev_combo.setCurrentIndex(i)
        form.addRow("Speakers:", self.out_dev_combo)

        root.addLayout(form)

        # Toggles
        self.wake_chk = QCheckBox(
            'Enable local "Hey WALCOM" wake word (auto-sleeps after 2 min of silence; zero cloud audio while asleep)'
        )
        self.wake_chk.setChecked(settings.wake_word_enabled)
        root.addWidget(self.wake_chk)

        self.top_chk = QCheckBox("Keep WALCOM window always on top")
        self.top_chk.setChecked(settings.always_on_top)
        root.addWidget(self.top_chk)

        self.barge_chk = QCheckBox("Allow interrupting while WALCOM speaks (best with headphones)")
        self.barge_chk.setChecked(settings.barge_in)
        root.addWidget(self.barge_chk)

        self.confirm_voice_chk = QCheckBox("Read safety confirmation prompts out loud")
        self.confirm_voice_chk.setChecked(settings.speak_confirmations)
        root.addWidget(self.confirm_voice_chk)

        self.search_chk = QCheckBox("Enable Google Search for live facts and news (Cloud mode)")
        self.search_chk.setChecked(settings.google_search)
        root.addWidget(self.search_chk)

        self.boot_chk = QCheckBox("Start WALCOM automatically when Windows signs in")
        self.boot_chk.setChecked(settings.start_on_boot)
        root.addWidget(self.boot_chk)

        self.tray_chk = QCheckBox("Keep running in the Windows system tray when window is closed")
        self.tray_chk.setChecked(settings.minimize_to_tray)
        root.addWidget(self.tray_chk)

        self.crash_chk = QCheckBox("Save scrubbed local crash diagnostics (opt-in)")
        self.crash_chk.setChecked(settings.crash_reports_opt_in)
        root.addWidget(self.crash_chk)

        self.policy_chk = QCheckBox("Care / School Safety Lock: block PC shutdown, restart, and sign-out")
        self.policy_chk.setChecked(settings.policy_lock_critical)
        root.addWidget(self.policy_chk)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._save_and_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _toggle_key_visibility(self, checked: bool) -> None:
        self.api_key_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.show_key_btn.setText("Hide" if checked else "Show")

    def _run_ollama_probe(self) -> None:
        self.test_ollama_btn.setEnabled(False)
        self.probe_lbl.setText("Testing offline server…")
        url = self.ollama_url_edit.text().strip()
        model = self.ollama_model_combo.currentText().strip()

        def _work() -> None:
            res = probe_local_llm(url, model)
            self._sig.probe_done.emit(res.ok, res.message)

        threading.Thread(target=_work, daemon=True).start()

    def _on_probe_done(self, ok: bool, msg: str) -> None:
        self.test_ollama_btn.setEnabled(True)
        color = "#10b981" if ok else "#f59e0b"
        self.probe_lbl.setStyleSheet(f"font-size: 11px; color: {color};")
        self.probe_lbl.setText(msg)

    def _download_neural_voice(self) -> None:
        self.dl_voice_btn.setEnabled(False)
        self.dl_voice_btn.setText("Downloading…")

        def _work() -> None:
            try:
                p = download_piper_voice("en")
                self._sig.voice_done.emit(True, f"✓ Neural Voice Ready ({p.stem})")
            except Exception as e:
                self._sig.voice_done.emit(False, f"Download failed: {e}")

        threading.Thread(target=_work, daemon=True).start()

    def _on_voice_done(self, ok: bool, msg: str) -> None:
        if ok:
            self.dl_voice_btn.setText("✓ Neural Voice Ready")
        else:
            self.dl_voice_btn.setEnabled(True)
            self.dl_voice_btn.setText("Retry Neural Voice")
            self.probe_lbl.setText(msg)

    def _save_and_accept(self) -> None:
        s = self.settings
        s.active_pack = str(self.pack_combo.currentData() or "general")
        s.preferred_language = str(self.lang_combo.currentData() or "auto")
        s.engine_mode = str(self.engine_combo.currentData() or "hybrid")
        s.set_api_key(self.api_key_edit.text().strip())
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
        s.start_on_boot = self.boot_chk.isChecked()
        s.minimize_to_tray = self.tray_chk.isChecked()
        s.crash_reports_opt_in = self.crash_chk.isChecked()
        s.policy_lock_critical = self.policy_chk.isChecked()
        s.save()
        set_autostart(s.start_on_boot)
        self.accept()
