"""First-Run Interactive Onboarding Wizard for WALCOM (Monochrome White-on-Black, Zero Icons)."""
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

        self.setWindowTitle(f"WELCOME TO WALCOM — {BRAND_NAME}")
        self.setStyleSheet(STYLESHEET)
        self.setFixedSize(520, 440)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        self.step_lbl = QLabel("STEP 1 OF 3")
        self.step_lbl.setStyleSheet("font-size: 11px; color: #ffffff; font-weight: 700; letter-spacing: 1px;")
        root.addWidget(self.step_lbl)

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)

        self._build_page_welcome()
        self._build_page_mic()
        self._build_page_ready()

        nav = QHBoxLayout()
        self.back_btn = QPushButton("BACK")
        self.back_btn.clicked.connect(self._go_back)
        self.back_btn.setVisible(False)
        nav.addWidget(self.back_btn)
        nav.addStretch(1)
        self.next_btn = QPushButton("NEXT")
        self.next_btn.setObjectName("sendBtn")
        self.next_btn.clicked.connect(self._go_next)
        nav.addWidget(self.next_btn)
        root.addLayout(nav)

        foot = QLabel(f"{BRAND_NAME} | {COPYRIGHT_NOTICE}")
        foot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        foot.setStyleSheet("font-size: 10px; color: #737373; letter-spacing: 0.5px;")
        root.addWidget(foot)

    # ── Pages ─────────────────────────────────────────────────────────────
    def _build_page_welcome(self) -> None:
        p = QWidget()
        lay = QVBoxLayout(p)
        lay.setSpacing(10)

        h = QLabel("CONTROL YOUR ENTIRE PC BY VOICE")
        h.setStyleSheet("font-size: 16px; font-weight: 700; letter-spacing: 0.8px;")
        lay.addWidget(h)

        desc = QLabel(
            "WALCOM controls desktop and web apps, plays YouTube directly, teaches uploaded "
            "study documents topic by topic, compiles opt-in email replies, and delivers "
            "Zimbabwe & global sector news briefings."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #a3a3a3; font-size: 12px;")
        lay.addWidget(desc)

        form = QFormLayout()
        self.name_edit = QLineEdit(self.settings.user_name)
        self.name_edit.setPlaceholderText("Optional (e.g. Tendai)")
        form.addRow("YOUR NAME:", self.name_edit)

        self.city_edit = QLineEdit()
        self.city_edit.setPlaceholderText("Optional (e.g. Harare)")
        form.addRow("HOME CITY:", self.city_edit)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("WALCOM-CORE NATIVE BRAIN (SELF-OWNED LOCAL VOICE — ZERO API KEY)", "walcom_core")
        self.mode_combo.addItem("HYBRID: CLOUD + AUTOMATIC LOCAL FALLBACK", "hybrid")
        self.mode_combo.addItem("LITE-QUOTA CLOUD (WHISPER + GEMINI FLASH-LITE)", "lite_cloud")
        self.mode_combo.addItem("OFFLINE ONLY (EXTERNAL OLLAMA)", "offline")
        cur_m = next((i for i in range(self.mode_combo.count()) if self.mode_combo.itemData(i) == self.settings.engine_mode), 1)
        self.mode_combo.setCurrentIndex(cur_m)
        form.addRow("AI ENGINE:", self.mode_combo)

        has_preconfigured_key = bool(self.settings.api_key) or self.settings.engine_mode == "walcom_core"
        self.key_edit = QLineEdit("" if has_preconfigured_key else self.settings.api_key)
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("Gemini API key (AIza...)")
        if has_preconfigured_key:
            ready_lbl = QLabel("PRE-CONFIGURED AND READY")
            ready_lbl.setStyleSheet("color: #ffffff; font-weight: 700; font-size: 11px;")
            form.addRow("CLOUD AI ENGINE:", ready_lbl)
            self.key_edit.setVisible(False)
        else:
            form.addRow("GEMINI API KEY:", self.key_edit)

        lay.addLayout(form)
        lay.addStretch(1)
        self.stack.addWidget(p)

    def _build_page_mic(self) -> None:
        p = QWidget()
        lay = QVBoxLayout(p)
        lay.setSpacing(10)

        h = QLabel("VERIFY MICROPHONE INPUT")
        h.setStyleSheet("font-size: 16px; font-weight: 700; letter-spacing: 0.8px;")
        lay.addWidget(h)

        self.mic_combo = QComboBox()
        self.mic_combo.addItem("SYSTEM DEFAULT MICROPHONE", "")
        for dev in list_devices("input"):
            self.mic_combo.addItem(dev, dev)
        lay.addWidget(self.mic_combo)

        self.meter = QProgressBar()
        self.meter.setRange(0, 100)
        self.meter.setValue(0)
        self.meter.setTextVisible(False)
        self.meter.setFixedHeight(16)
        self.meter.setStyleSheet(
            "QProgressBar { background:#080808; border:1px solid #404040; border-radius:4px; }"
            "QProgressBar::chunk { background:#ffffff; border-radius:3px; }"
        )
        lay.addWidget(self.meter)

        row = QHBoxLayout()
        self.test_mic_btn = QPushButton("TEST MICROPHONE")
        self.test_mic_btn.clicked.connect(self._toggle_mic_probe)
        row.addWidget(self.test_mic_btn)
        self.mic_status_lbl = QLabel("Click TEST MICROPHONE and speak normally")
        self.mic_status_lbl.setStyleSheet("color: #a3a3a3; font-size: 12px;")
        row.addWidget(self.mic_status_lbl, 1)
        lay.addLayout(row)

        self.wake_chk = QCheckBox('ENABLE LOCAL "HEY WALCOM" WAKE WORD')
        self.wake_chk.setChecked(self.settings.wake_word_enabled)
        lay.addWidget(self.wake_chk)

        self.gesture_chk = QCheckBox("ENABLE TOUCHLESS WEBCAM HAND GESTURES (LOCAL CPU)")
        self.gesture_chk.setChecked(self.settings.webcam_gestures_enabled)
        lay.addWidget(self.gesture_chk)

        lay.addStretch(1)
        self.stack.addWidget(p)

    def _build_page_ready(self) -> None:
        p = QWidget()
        lay = QVBoxLayout(p)
        lay.setSpacing(10)

        h = QLabel("STARTUP & BRIEFING PREFERENCES")
        h.setStyleSheet("font-size: 16px; font-weight: 700; letter-spacing: 0.8px;")
        lay.addWidget(h)

        tips = QLabel(
            "<b>VOICE COMMAND EXAMPLES:</b><br>"
            "- <i>\"Play Jah Prayzah on YouTube\"</i><br>"
            "- <i>\"Open Desktop/Biology.pdf and teach me\"</i><br>"
            "- <i>\"Give me Zimbabwe news in education, agriculture, finance, tech, and mining\"</i><br>"
            "- <i>\"Write a Word document on Desktop called Proposal\"</i><br>"
            "- Press <b>Ctrl+Space</b> from inside any application."
        )
        tips.setWordWrap(True)
        tips.setStyleSheet(
            "background:#080808; border:1px solid #333333; border-radius:6px; padding:11px; font-size:12px;"
        )
        lay.addWidget(tips)

        self.boot_chk = QCheckBox("START WALCOM AUTOMATICALLY WHEN WINDOWS SIGNS IN")
        self.boot_chk.setChecked(self.settings.start_on_boot)
        lay.addWidget(self.boot_chk)

        self.brief_chk = QCheckBox("RUN SECTOR NEWS & OPT-IN EMAIL BRIEFING ON STARTUP / LAPTOP WAKE")
        self.brief_chk.setChecked(self.settings.briefing_on_wake)
        lay.addWidget(self.brief_chk)

        self.crash_chk = QCheckBox("SAVE SCRUBBED LOCAL CRASH DIAGNOSTICS (OPTIONAL)")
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
            self.test_mic_btn.setText("STOP TEST")
            self.mic_status_lbl.setText("LISTENING — SPEAK NOW...")
        except Exception as e:
            self.mic_status_lbl.setText(f"MIC ERROR: {e}")

    def _stop_mic_probe(self) -> None:
        if self._test_mic is not None:
            self._test_mic.stop()
            self._test_mic = None
        self.test_mic_btn.setText("TEST MICROPHONE")
        self.meter.setValue(0)

    def _on_mic_level(self, lvl: float) -> None:
        pct = min(100, int(lvl * 450))
        self.meter.setValue(pct)
        if pct >= 12 and not self._mic_heard:
            self._mic_heard = True
            self.mic_status_lbl.setStyleSheet("color: #ffffff; font-weight: 700; font-size: 12px;")
            self.mic_status_lbl.setText("MICROPHONE SIGNAL VERIFIED")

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
        self.step_lbl.setText(f"STEP {idx + 1} OF 3")
        self.back_btn.setVisible(idx > 0)
        self.next_btn.setText("FINISH & LAUNCH WALCOM" if idx == 2 else "NEXT")

    def _finish(self) -> None:
        s = self.settings
        s.user_name = self.name_edit.text().strip()
        s.engine_mode = str(self.mode_combo.currentData() or "hybrid")
        if self.key_edit.isVisible() and self.key_edit.text().strip():
            s.set_api_key(self.key_edit.text().strip())
        s.input_device = str(self.mic_combo.currentData() or "")
        s.wake_word_enabled = self.wake_chk.isChecked()
        s.webcam_gestures_enabled = self.gesture_chk.isChecked()
        s.start_on_boot = self.boot_chk.isChecked()
        s.briefing_on_wake = self.brief_chk.isChecked()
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
