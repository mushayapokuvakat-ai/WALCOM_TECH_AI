"""Settings dialog for WALCOM."""
from __future__ import annotations

from PySide6.QtCore import Qt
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
from ..settings import DEFAULT_MODEL, FALLBACK_MODELS, VOICES, Settings

MIC_MODES = [
    ("always", "Always listening (Ctrl+Space mutes/unmutes)"),
    ("ptt", "Push-to-talk (hold Ctrl+Space or Talk button)"),
    ("toggle", "Toggle (press Ctrl+Space to open/close mic)"),
]


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("WALCOM — Settings")
        self.setMinimumWidth(460)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setSpacing(12)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setSpacing(10)

        # API Key row with Show/Hide toggle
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

        self.assistant_edit = QLineEdit(settings.assistant_name or "WALCOM")
        form.addRow("Assistant name:", self.assistant_edit)

        self.user_edit = QLineEdit(settings.user_name)
        self.user_edit.setPlaceholderText("Optional — how WALCOM greets you")
        form.addRow("Your name:", self.user_edit)

        self.voice_combo = QComboBox()
        self.voice_combo.addItems(VOICES)
        if settings.voice in VOICES:
            self.voice_combo.setCurrentText(settings.voice)
        form.addRow("Voice:", self.voice_combo)

        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        models = list(dict.fromkeys([settings.model, DEFAULT_MODEL, *FALLBACK_MODELS]))
        self.model_combo.addItems([m for m in models if m])
        self.model_combo.setCurrentText(settings.model or DEFAULT_MODEL)
        form.addRow("Live model:", self.model_combo)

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

        self.top_chk = QCheckBox("Keep WALCOM window always on top")
        self.top_chk.setChecked(settings.always_on_top)
        root.addWidget(self.top_chk)

        self.barge_chk = QCheckBox("Allow interrupting while WALCOM speaks (best with headphones)")
        self.barge_chk.setChecked(settings.barge_in)
        root.addWidget(self.barge_chk)

        self.confirm_voice_chk = QCheckBox("Read safety confirmation prompts out loud")
        self.confirm_voice_chk.setChecked(settings.speak_confirmations)
        root.addWidget(self.confirm_voice_chk)

        self.search_chk = QCheckBox("Enable Google Search for live facts and news")
        self.search_chk.setChecked(settings.google_search)
        root.addWidget(self.search_chk)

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

    def _save_and_accept(self) -> None:
        s = self.settings
        s.set_api_key(self.api_key_edit.text().strip())
        s.assistant_name = self.assistant_edit.text().strip() or "WALCOM"
        s.user_name = self.user_edit.text().strip()
        s.voice = self.voice_combo.currentText()
        s.model = self.model_combo.currentText().strip() or DEFAULT_MODEL
        s.mic_mode = str(self.mic_mode_combo.currentData() or "always")
        s.input_device = str(self.in_dev_combo.currentData() or "")
        s.output_device = str(self.out_dev_combo.currentData() or "")
        s.always_on_top = self.top_chk.isChecked()
        s.barge_in = self.barge_chk.isChecked()
        s.speak_confirmations = self.confirm_voice_chk.isChecked()
        s.google_search = self.search_chk.isChecked()
        s.save()
        self.accept()
