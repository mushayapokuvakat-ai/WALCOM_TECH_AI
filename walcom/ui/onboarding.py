"""First-Run Interactive Onboarding Wizard for WALCOM (with live Microphone Test Meter)."""
from __future__ import annotations

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import BRAND_NAME, COPYRIGHT_NOTICE
from ..engine.audio_io import Microphone, list_devices
from ..memory import MEMORY
from ..settings import Settings
from ..startup import set_autostart
from .hud import STYLESHEET


class _MicBridge(QObject):
    level = Signal(float)


class OnboardingWizard(QDialog):
    def __init__(self, settings: Settings, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self._test_mic: Microphone | None = None
        self._mic_heard = False
        self._bridge = _MicBridge()
        self._bridge.level.connect(self._on_mic_level)

        self.setWindowTitle(f"Welcome to WALCOM™ — {BRAND_NAME}")
        self.setStyleSheet(STYLESHEET)
        self.setFixedSize(500, 415)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        self.step_lbl = QLabel("Step 1 of 3")
        self.step_lbl.setStyleSheet("font-size: 11px; color: #38bdf8; font-weight: 700;")
        root.addWidget(self.step_lbl)

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)

        self._build_page_welcome()
        self._build_page_mic()
        self._build_page_ready()

        nav = QHBoxLayout()
        self.back_btn = QPushButton("Back")
        self.back_btn.clicked.connect(self._go_back)
        self.back_btn.setVisible(False)
        nav.addWidget(self.back_btn)
        nav.addStretch(1)
        self.next_btn = QPushButton("Next →")
        self.next_btn.setObjectName("sendBtn")
        self.next_btn.clicked.connect(self._go_next)
        nav.addWidget(self.next_btn)
        root.addLayout(nav)

        foot = QLabel(f"{BRAND_NAME} · {COPYRIGHT_NOTICE}")
        foot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        foot.setStyleSheet("font-size: 10px; color: #64748b;")
        root.addWidget(foot)

    # ── Pages ─────────────────────────────────────────────────────────────
    def _build_page_welcome(self) -> None:
        p = QWidget()
        lay = QVBoxLayout(p)
        lay.setSpacing(10)

        h = QLabel("Control Your Entire PC by Voice")
        h.setStyleSheet("font-size: 18px; font-weight: 700;")
        lay.addWidget(h)

        desc = QLabel(
            "WALCOM lets you open apps, click buttons by name, dictate into any window, "
            "manage files with undo, and run research — online or offline."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #94a3b8; font-size: 12px;")
        lay.addWidget(desc)

        form = QFormLayout()
        self.name_edit = QLineEdit(self.settings.user_name)
        self.name_edit.setPlaceholderText("Optional (e.g. Alex)")
        form.addRow("Your name:", self.name_edit)

        self.city_edit = QLineEdit()
        self.city_edit.setPlaceholderText("Optional, for weather & briefings (e.g. Johannesburg)")
        form.addRow("Home city:", self.city_edit)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Hybrid: Gemini Cloud + Automatic Offline Fallback", "hybrid")
        self.mode_combo.addItem("Cloud only (Gemini Live)", "cloud")
        self.mode_combo.addItem("Offline only (100% Local)", "offline")
        form.addRow("AI Engine:", self.mode_combo)

        self.key_edit = QLineEdit(self.settings.api_key)
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("Paste free Gemini API key (aistudio.google.com/apikey)")
        form.addRow("Gemini API key:", self.key_edit)

        lay.addLayout(form)
        lay.addStretch(1)
        self.stack.addWidget(p)

    def _build_page_mic(self) -> None:
        p = QWidget()
        lay = QVBoxLayout(p)
        lay.setSpacing(10)

        h = QLabel("Prove WALCOM Hears You")
        h.setStyleSheet("font-size: 17px; font-weight: 700;")
        lay.addWidget(h)

        self.mic_combo = QComboBox()
        self.mic_combo.addItem("System default microphone", "")
        for dev in list_devices("input"):
            self.mic_combo.addItem(dev, dev)
        lay.addWidget(self.mic_combo)

        self.meter = QProgressBar()
        self.meter.setRange(0, 100)
        self.meter.setValue(0)
        self.meter.setTextVisible(False)
        self.meter.setFixedHeight(18)
        self.meter.setStyleSheet(
            "QProgressBar { background:#1e293b; border:1px solid #334155; border-radius:8px; }"
            "QProgressBar::chunk { background:#10b981; border-radius:7px; }"
        )
        lay.addWidget(self.meter)

        row = QHBoxLayout()
        self.test_mic_btn = QPushButton("🎤 Test Microphone")
        self.test_mic_btn.clicked.connect(self._toggle_mic_probe)
        row.addWidget(self.test_mic_btn)
        self.mic_status_lbl = QLabel("Click Test Microphone and say 'Hello'")
        self.mic_status_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        row.addWidget(self.mic_status_lbl, 1)
        lay.addLayout(row)

        self.wake_chk = QCheckBox('Enable local "Hey WALCOM" wake word (auto-sleeps when quiet)')
        self.wake_chk.setChecked(self.settings.wake_word_enabled)
        lay.addWidget(self.wake_chk)

        lay.addStretch(1)
        self.stack.addWidget(p)

    def _build_page_ready(self) -> None:
        p = QWidget()
        lay = QVBoxLayout(p)
        lay.setSpacing(10)

        h = QLabel("You're Ready to Go")
        h.setStyleSheet("font-size: 17px; font-weight: 700;")
        lay.addWidget(h)

        tips = QLabel(
            "<b>Try saying right away:</b><br>"
            "• <i>\"Open Notepad and type hello world\"</i><br>"
            "• <i>\"Click Save\"</i> (clicks buttons in any app by name)<br>"
            "• <i>\"Show mouse grid\"</i> (numbered 1–36 overlay for anything else)<br>"
            "• <i>\"Start dictation\"</i> → speak freely → <i>\"Stop dictation\"</i><br>"
            "• <i>\"Undo that\"</i> (reverses file & theme changes)<br>"
            "• Press <b>Ctrl+Space</b> from inside any app."
        )
        tips.setWordWrap(True)
        tips.setStyleSheet(
            "background:#162033; border:1px solid #26334d; border-radius:10px; padding:12px; font-size:12px;"
        )
        lay.addWidget(tips)

        self.boot_chk = QCheckBox("Start WALCOM automatically when I sign in to Windows")
        self.boot_chk.setChecked(self.settings.start_on_boot)
        lay.addWidget(self.boot_chk)

        self.crash_chk = QCheckBox("Save scrubbed local crash diagnostics to help fix bugs (optional)")
        self.crash_chk.setChecked(self.settings.crash_reports_opt_in)
        lay.addWidget(self.crash_chk)

        lay.addStretch(1)
        self.stack.addWidget(p)

    # ── Mic test & navigation ─────────────────────────────────────────────
    def _toggle_mic_probe(self) -> None:
        if self._test_mic is not None:
            self._stop_mic_probe()
            return
        dev = str(self.mic_combo.currentData() or "")
        try:
            self._test_mic = Microphone(
                on_chunk=lambda _pcm, lvl: self._bridge.level.emit(lvl),
                device=dev,
            )
            self._test_mic.start()
            self.test_mic_btn.setText("Stop Test")
            self.mic_status_lbl.setText("Listening — speak normally…")
        except Exception as e:
            self.mic_status_lbl.setText(f"Mic error: {e}")

    def _stop_mic_probe(self) -> None:
        if self._test_mic is not None:
            self._test_mic.stop()
            self._test_mic = None
        self.test_mic_btn.setText("🎤 Test Microphone")
        self.meter.setValue(0)

    def _on_mic_level(self, lvl: float) -> None:
        pct = min(100, int(lvl * 450))
        self.meter.setValue(pct)
        if pct >= 12 and not self._mic_heard:
            self._mic_heard = True
            self.mic_status_lbl.setStyleSheet("color: #10b981; font-weight: 700; font-size: 12px;")
            self.mic_status_lbl.setText("✓ Microphone hears you loud and clear!")

    def _go_back(self) -> None:
        self._stop_mic_probe()
        idx = max(0, self.stack.currentIndex() - 1)
        self._set_step(idx)

    def _go_next(self) -> None:
        self._stop_mic_probe()
        idx = self.stack.currentIndex()
        if idx < 2:
            self._set_step(idx + 1)
            return
        self._finish()

    def _set_step(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)
        self.step_lbl.setText(f"Step {idx + 1} of 3")
        self.back_btn.setVisible(idx > 0)
        self.next_btn.setText("Finish & Start WALCOM" if idx == 2 else "Next →")

    def _finish(self) -> None:
        s = self.settings
        s.user_name = self.name_edit.text().strip()
        s.engine_mode = str(self.mode_combo.currentData() or "hybrid")
        if self.key_edit.text().strip():
            s.set_api_key(self.key_edit.text().strip())
        s.input_device = str(self.mic_combo.currentData() or "")
        s.wake_word_enabled = self.wake_chk.isChecked()
        s.start_on_boot = self.boot_chk.isChecked()
        s.crash_reports_opt_in = self.crash_chk.isChecked()
        s.onboarding_completed = True
        s.save()

        set_autostart(s.start_on_boot)
        city = self.city_edit.text().strip()
        if city:
            try:
                MEMORY.add(f"Home city is {city}", category="location")
            except Exception:
                pass
        self.accept()

    def closeEvent(self, ev) -> None:
        self._stop_mic_probe()
        super().closeEvent(ev)
