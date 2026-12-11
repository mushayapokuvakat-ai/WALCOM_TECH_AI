"""WALCOM Desktop Command HUD v2.0 (Pure Monochrome White-on-Black, Zero Icons/Emojis, 60-FPS Gesture Core).

Bridges background threads (Gemini Live / Hybrid engine, global hotkey, webcam
touchless gesture watcher, lid-wake briefing, and Anywhere Internet remote) onto
the Qt main thread strictly via Signal emissions so UI updates are 100% thread-safe.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import html
import math
import sys
import threading
import time
import webbrowser

from PySide6.QtCore import QObject, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QFont,
    QGuiApplication,
    QIcon,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .. import BRAND_NAME, COPYRIGHT_NOTICE, __version__
from ..briefing import should_run_auto_briefing
from ..dictation import DICTATION
from ..email_client import EMAILS
from ..engine.hybrid_engine import HybridEngine
from ..engine.live_session import EngineCallbacks, _speak_local_notice
from ..gestures import WebcamGestureWatcher
from ..hotkey import GlobalHotkey
from ..remote import PhoneDashboardServer
from ..research import RESEARCH, ResearchTask
from ..routines import ROUTINES, Routine
from ..safety import ConfirmRequest, Gate
from ..settings import Settings
from ..tools.base import Risk, load_all_tools
from ..tools.grid import GRID
from ..tools.verticals import set_pack_listener
from ..tunnel import AnywhereTunnel, TelegramRemoteBridge
from ..tutor import TUTOR
from ..updater import check_github_release
from .companion_panels import CompanionHubDialog
from .mouse_grid import MouseGridOverlay
from .phone_dialog import PhoneCompanionDialog
from .settings_dialog import SettingsDialog

WM_POWERBROADCAST = 0x0218
PBT_APMRESUMESUSPEND = 0x0007
PBT_APMRESUMEAUTOMATIC = 0x0012

STYLESHEET = """
QMainWindow, QDialog {
    background-color: #000000;
    color: #ffffff;
    font-family: "Segoe UI", "Consolas", sans-serif;
    font-size: 13px;
}
QLabel {
    color: #ffffff;
}
QScrollArea {
    background: #000000;
    border: none;
}
QScrollBar:vertical {
    background: #080808;
    width: 10px;
    margin: 0px;
    border-left: 1px solid #1f1f1f;
}
QScrollBar::handle:vertical {
    background: #ffffff;
    min-height: 28px;
    border-radius: 4px;
    margin: 2px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: #080808;
}
#feedContainer {
    background: #000000;
}
#headerBar {
    background-color: #000000;
    border-bottom: 1px solid #262626;
}
#actionStrip {
    background-color: #050505;
    border-bottom: 1px solid #262626;
}
#bottomBar {
    background-color: #000000;
    border-top: 1px solid #262626;
}
QTabWidget::pane {
    border: 1px solid #262626;
    background: #000000;
}
QTabBar::tab {
    background: #080808;
    color: #a3a3a3;
    border: 1px solid #262626;
    padding: 7px 13px;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.8px;
}
QTabBar::tab:selected {
    background: #ffffff;
    color: #000000;
    border-color: #ffffff;
}
QTableWidget {
    background-color: #050505;
    color: #ffffff;
    gridline-color: #1f1f1f;
    border: 1px solid #262626;
}
QHeaderView::section {
    background-color: #0d0d0d;
    color: #a3a3a3;
    border: 1px solid #1f1f1f;
    padding: 5px;
    font-size: 11px;
    font-weight: 700;
}
QLineEdit, QComboBox, QPlainTextEdit, QSpinBox {
    background-color: #080808;
    color: #ffffff;
    border: 1px solid #383838;
    border-radius: 5px;
    padding: 7px 10px;
    selection-background-color: #ffffff;
    selection-color: #000000;
}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus, QSpinBox:focus {
    border-color: #ffffff;
}
QPushButton {
    background-color: #0a0a0a;
    color: #ffffff;
    border: 1px solid #383838;
    border-radius: 5px;
    padding: 7px 11px;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.6px;
}
QPushButton:hover {
    background-color: #1c1c1c;
    border-color: #ffffff;
}
QPushButton:pressed {
    background-color: #ffffff;
    color: #000000;
}
#micActiveBtn, #sendBtn, #approveBtn, #dictateActiveBtn {
    background-color: #ffffff;
    border: 1px solid #ffffff;
    color: #000000;
}
#micActiveBtn:hover, #sendBtn:hover, #approveBtn:hover, #dictateActiveBtn:hover {
    background-color: #e5e5e5;
}
#micMutedBtn {
    background-color: #0d0d0d;
    border: 1px solid #404040;
    color: #a3a3a3;
}
#confirmBanner {
    background-color: #080808;
    border: 1px solid #ffffff;
    border-radius: 6px;
}
#confirmCriticalBanner {
    background-color: #0d0d0d;
    border: 2px solid #ffffff;
    border-radius: 6px;
}
#cancelBtn {
    background-color: #000000;
    border: 1px solid #737373;
    color: #ffffff;
}
#cancelBtn:hover {
    border-color: #ffffff;
}
QCheckBox {
    color: #e5e5e5;
    spacing: 8px;
    font-size: 11px;
}
"""

HIGH_CONTRAST_STYLESHEET = STYLESHEET + """
QMainWindow, QDialog, #headerBar, #bottomBar {
    background-color: #000000;
    color: #ffffff;
    font-size: 15px;
    font-weight: 700;
}
QLabel { color: #ffffff; font-size: 15px; }
QLineEdit, QComboBox, QPushButton {
    background-color: #000000;
    color: #ffffff;
    border: 2px solid #ffffff;
    font-size: 14px;
    padding: 9px 12px;
}
"""


class _Bridge(QObject):
    status = Signal(str, str)
    transcript = Signal(str, str, bool)
    tool_event = Signal(str, dict, dict)
    confirm = Signal(object)
    levels = Signal(float, float)
    hotkey_edge = Signal(bool)
    grid_state = Signal(bool, object)
    dictation_state = Signal(bool)
    routine_fired = Signal(object)
    research_done = Signal(object)
    companion_changed = Signal()
    remote_cmd = Signal(str)
    remote_confirm = Signal(bool)
    pack_changed = Signal(str)
    update_found = Signal(str, str)
    gesture_detected = Signal(str)


class GestureCoreWidget(QWidget):
    """60-FPS Pure White-on-Black Procedural Live Audio & Air-Gesture Canvas."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(96)
        self._state = "disconnected"
        self._mic_lvl = 0.0
        self._spk_lvl = 0.0
        self._phase = 0.0
        self._gesture_label = ""
        self._gesture_until = 0.0
        self._cam_enabled = False

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(18)  # ~55-60 FPS smooth procedural canvas

    def set_state(self, state: str) -> None:
        self._state = (state or "disconnected").lower()
        self.update()

    def set_cam_enabled(self, enabled: bool) -> None:
        self._cam_enabled = bool(enabled)
        self.update()

    def flash_gesture(self, gesture_name: str) -> None:
        self._gesture_label = gesture_name.replace("_", " ").upper()
        self._gesture_until = time.monotonic() + 1.8
        self.update()

    def set_levels(self, mic: float, spk: float) -> None:
        self._mic_lvl = self._mic_lvl * 0.55 + min(1.0, mic * 5.0) * 0.45
        self._spk_lvl = self._spk_lvl * 0.50 + min(1.0, spk * 5.0) * 0.50
        self.update()

    def _tick(self) -> None:
        speed = 0.11 if self._state in ("listening", "speaking", "thinking", "connecting") else 0.03
        self._phase = (self._phase + speed) % (math.pi * 20.0)
        if self._state != "disconnected" or time.monotonic() < self._gesture_until:
            self.update()

    def paintEvent(self, _ev: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = float(self.width())
        h = float(self.height())
        cx, cy = w / 2.0, h / 2.0

        # Pure #000000 void background + bottom hairline
        p.fillRect(QRectF(0, 0, w, h), QColor("#000000"))
        p.setPen(QPen(QColor(255, 255, 255, 38), 1.0))
        p.drawLine(QPointF(0, h - 1), QPointF(w, h - 1))

        # Corner monochrome tracking reticles
        gesture_hot = time.monotonic() < self._gesture_until
        reticle_alpha = 245 if gesture_hot else 85
        reticle_w = 2.0 if gesture_hot else 1.0
        p.setPen(QPen(QColor(255, 255, 255, reticle_alpha), reticle_w))
        m, arm = 10.0, 9.0
        for sx, sy, dx, dy in (
            (m, m, 1, 1),
            (w - m, m, -1, 1),
            (m, h - m, 1, -1),
            (w - m, h - m, -1, -1),
        ):
            p.drawLine(QPointF(sx, sy), QPointF(sx + dx * arm, sy))
            p.drawLine(QPointF(sx, sy), QPointF(sx, sy + dy * arm))

        # Subtle center horizon
        p.setPen(QPen(QColor(255, 255, 255, 28), 1.0))
        p.drawLine(QPointF(24, cy), QPointF(w - 24, cy))

        st = self._state
        if st == "listening":
            # Multi-layered harmonic white sine ribbons driven by live microphone energy
            amp_base = 5.0 + self._mic_lvl * 28.0
            for idx, (freq, alpha, lw, ph_mul) in enumerate(
                ((2.2, 235, 1.8, 1.0), (3.4, 135, 1.2, -1.3), (4.8, 70, 1.0, 1.7))
            ):
                path = QPainterPath()
                span = max(40.0, w - 56.0)
                steps = 64
                for i in range(steps + 1):
                    t = i / steps
                    x = 28.0 + t * span
                    env = math.sin(math.pi * t) ** 1.35
                    y = cy + math.sin(t * math.pi * freq + self._phase * ph_mul + idx) * amp_base * env
                    if i == 0:
                        path.moveTo(x, y)
                    else:
                        path.lineTo(x, y)
                p.setPen(QPen(QColor(255, 255, 255, alpha), lw))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(path)

        elif st in ("thinking", "connecting"):
            # 3D-projected rotating monochrome orbital ellipses & phase nodes
            for i, (rx, ry, alpha) in enumerate(((46.0, 14.0, 220), (34.0, 24.0, 145), (56.0, 9.0, 90))):
                p.save()
                p.translate(cx, cy)
                deg = (self._phase * 28.0 * (1 if i % 2 == 0 else -1)) + (i * 58.0)
                p.rotate(deg)
                p.setPen(QPen(QColor(255, 255, 255, alpha), 1.3))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QRectF(-rx, -ry, rx * 2, ry * 2))
                ang = self._phase * (1.4 + i * 0.3)
                nx = rx * math.cos(ang)
                ny = ry * math.sin(ang)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255, 245))
                p.drawEllipse(QRectF(nx - 2.5, ny - 2.5, 5.0, 5.0))
                p.restore()

        elif st == "speaking":
            # Symmetric white vertical acoustic bars driven by live speaker output energy
            bars = 29
            spacing = min(11.0, max(6.0, (w - 80.0) / bars))
            start_x = cx - ((bars - 1) * spacing) / 2.0
            energy = 0.22 + self._spk_lvl * 0.85
            for i in range(bars):
                dist = abs(i - (bars - 1) / 2.0) / ((bars - 1) / 2.0)
                wave = 0.5 + 0.5 * math.sin(self._phase * 2.1 + i * 0.55)
                bh = max(3.0, (1.0 - dist * 0.72) * (6.0 + 52.0 * energy * wave))
                alpha = int(120 + 135 * (1.0 - dist * 0.6))
                bx = start_x + i * spacing
                p.setPen(QPen(QColor(255, 255, 255, alpha), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(bx, cy - bh / 2.0), QPointF(bx, cy + bh / 2.0))

        else:
            # Calm monochrome geometric idle ring
            pulse = 1.5 * math.sin(self._phase)
            r = 14.0 + pulse
            p.setPen(QPen(QColor(255, 255, 255, 130 if st != "error" else 220), 1.3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 180))
            p.drawEllipse(QRectF(cx - 2.5, cy - 2.5, 5.0, 5.0))

        # Crisp monochrome telemetry labels
        font = QFont("Consolas", 8, QFont.Weight.Bold)
        p.setFont(font)
        p.setPen(QColor(255, 255, 255, 150))
        p.drawText(QRectF(16, h - 20, 180, 14), Qt.AlignmentFlag.AlignLeft, f"CORE: {st.upper()}")

        right_tag = (
            f"GESTURE: {self._gesture_label}"
            if gesture_hot
            else ("CAM GESTURES: ACTIVE" if self._cam_enabled else "LIVE WAVEFORM: 60 FPS")
        )
        p.setPen(QColor(255, 255, 255, 255 if gesture_hot else 135))
        p.drawText(QRectF(w - 230, h - 20, 214, 14), Qt.AlignmentFlag.AlignRight, right_tag)


# Backward-compatible alias if imported anywhere
PulseOrb = GestureCoreWidget


class WalcomHUD(QMainWindow):
    def __init__(self, settings: Settings, auto_start: bool = True) -> None:
        super().__init__()
        self.settings = settings
        self._auto_start_mode = auto_start
        self._force_quit = not auto_start
        self._closed = False
        self._state = "disconnected"
        self._active_confirm: ConfirmRequest | None = None
        self._live_bubbles: dict[str, QLabel] = {}

        self._bridge = _Bridge()
        self._bridge.status.connect(self._on_status)
        self._bridge.transcript.connect(self._on_transcript)
        self._bridge.tool_event.connect(self._on_tool_event)
        self._bridge.confirm.connect(self._on_confirm)
        self._bridge.levels.connect(self._on_levels)
        self._bridge.hotkey_edge.connect(self._on_hotkey_edge)
        self._bridge.grid_state.connect(self._on_grid_state)
        self._bridge.dictation_state.connect(self._on_dictation_state)
        self._bridge.routine_fired.connect(self._on_routine_fired)
        self._bridge.research_done.connect(self._on_research_done)
        self._bridge.companion_changed.connect(self._on_companion_changed)
        self._bridge.remote_cmd.connect(self.engine_send_from_remote)
        self._bridge.remote_confirm.connect(self._resolve_confirm)
        self._bridge.pack_changed.connect(self._apply_pack_ui)
        self._bridge.update_found.connect(self._on_update_found)
        self._bridge.gesture_detected.connect(self._on_webcam_gesture)
        set_pack_listener(lambda pk: self._bridge.pack_changed.emit(pk))

        load_all_tools()
        self._quick_gate = Gate(
            confirmer=lambda _p, _r: False,
            on_event=lambda n, a, res: self._bridge.tool_event.emit(n, a, res),
        )
        self.phone_server = PhoneDashboardServer(
            on_command=lambda txt: self._bridge.remote_cmd.emit(txt),
            on_quick_tool=self._quick_gate.run,
            on_confirm_answer=lambda ok: self._bridge.remote_confirm.emit(ok),
            port=settings.remote_port or 8765,
        )
        self.anywhere_tunnel = AnywhereTunnel()
        self.telegram_bridge = TelegramRemoteBridge(
            on_command=lambda txt: self._bridge.remote_cmd.emit(txt)
        )
        self.gesture_watcher = WebcamGestureWatcher(
            on_gesture=lambda g: self._bridge.gesture_detected.emit(g)
        )

        self._hub_dialog: CompanionHubDialog | None = None
        self._phone_dialog: PhoneCompanionDialog | None = None
        self._tray: QSystemTrayIcon | None = None
        self.grid_overlay = MouseGridOverlay()
        GRID.set_listener(lambda vis, rect: self._bridge.grid_state.emit(vis, rect))
        DICTATION.set_listener(lambda en: self._bridge.dictation_state.emit(en))
        TUTOR.set_listener(lambda: self._bridge.companion_changed.emit())
        EMAILS.set_listener(lambda: self._bridge.companion_changed.emit())
        ROUTINES.set_handlers(
            on_fire=lambda r: self._bridge.routine_fired.emit(r),
            on_change=lambda: self._bridge.companion_changed.emit(),
        )
        RESEARCH.set_handlers(
            on_complete=lambda t: self._bridge.research_done.emit(t),
            on_update=lambda: self._bridge.companion_changed.emit(),
        )

        self.engine = HybridEngine(
            settings,
            EngineCallbacks(
                on_status=lambda s, d="": self._bridge.status.emit(s, d),
                on_transcript=lambda r, t, f: self._bridge.transcript.emit(r, t, f),
                on_tool_event=lambda n, a, res: self._bridge.tool_event.emit(n, a, res),
                on_confirm=lambda req: self._bridge.confirm.emit(req),
                on_levels=lambda m, s: self._bridge.levels.emit(m, s),
            ),
        )
        self.hotkey = GlobalHotkey(
            on_press=lambda: self._bridge.hotkey_edge.emit(True),
            on_release=lambda: self._bridge.hotkey_edge.emit(False),
        )

        self._build_ui()
        self._apply_window_flags(initial=True)
        self._position_bottom_right()
        if auto_start:
            self._setup_tray()
            self._sync_optional_services()
        self.hotkey.start()

        if auto_start:
            ROUTINES.start()
            QTimer.singleShot(200, self._startup_flow)

    # ── UI construction (Pure Monochrome White-on-Black, Zero Icons/Emojis) ─
    def _build_ui(self) -> None:
        self.setStyleSheet(STYLESHEET)
        self.setWindowTitle(f"{self.settings.assistant_name} — VOICE PC CONTROL")
        self.resize(470, 620)
        self.setMinimumSize(400, 480)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 1. Pure Typographic Monochrome Header Bar
        header = QFrame()
        header.setObjectName("headerBar")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(14, 10, 14, 10)
        hl.setSpacing(6)

        titles = QVBoxLayout()
        titles.setSpacing(1)
        self.title_lbl = QLabel(self.settings.assistant_name.upper())
        self.title_lbl.setStyleSheet("font-size: 15px; font-weight: 800; letter-spacing: 1.6px; color: #ffffff;")
        self.brand_sub_lbl = QLabel(BRAND_NAME.upper())
        self.brand_sub_lbl.setStyleSheet("font-size: 9px; font-weight: 700; color: #a3a3a3; letter-spacing: 1.3px;")
        self.status_lbl = QLabel("READY")
        self.status_lbl.setStyleSheet("font-size: 10px; color: #d4d4d4; letter-spacing: 0.6px;")
        titles.addWidget(self.title_lbl)
        titles.addWidget(self.brand_sub_lbl)
        titles.addWidget(self.status_lbl)
        hl.addLayout(titles, 1)

        self.power_btn = QPushButton("STOP")
        self.power_btn.clicked.connect(self._toggle_power)
        hl.addWidget(self.power_btn)

        self.phone_btn = QPushButton("REMOTE")
        self.phone_btn.setToolTip("Local Wi-Fi & Anywhere Internet Remote Control")
        self.phone_btn.clicked.connect(self.open_phone_remote)
        hl.addWidget(self.phone_btn)

        self.hub_btn = QPushButton("HUB")
        self.hub_btn.setToolTip("Tutor, Mail, Memory, Routines, Research & Plugins")
        self.hub_btn.clicked.connect(lambda: self.open_companion_hub(0))
        hl.addWidget(self.hub_btn)

        self.settings_btn = QPushButton("SETTINGS")
        self.settings_btn.setToolTip("Configure Engine, Briefing, Opt-In Email & Policies")
        self.settings_btn.clicked.connect(self.open_settings)
        hl.addWidget(self.settings_btn)

        root.addWidget(header)

        # 1b. 60-FPS Live Monochrome Gesture Core Canvas
        self.orb = GestureCoreWidget()
        self.orb.set_cam_enabled(self.settings.webcam_gestures_enabled)
        root.addWidget(self.orb)

        # 1c. Workspace Quick-Action Strip (Upload Tutor, Tutor Syllabus, Mail Drafts, News Briefing)
        strip = QFrame()
        strip.setObjectName("actionStrip")
        sl = QHBoxLayout(strip)
        sl.setContentsMargins(10, 6, 10, 6)
        sl.setSpacing(6)

        self.upload_tutor_btn = QPushButton("UPLOAD & TEACH")
        self.upload_tutor_btn.setToolTip("Upload a PDF, Word, PowerPoint, or text file to learn topic-by-topic")
        self.upload_tutor_btn.clicked.connect(self._quick_upload_and_teach)
        sl.addWidget(self.upload_tutor_btn)

        self.tutor_hub_btn = QPushButton("TUTOR")
        self.tutor_hub_btn.clicked.connect(lambda: self.open_companion_hub(0))
        sl.addWidget(self.tutor_hub_btn)

        self.mail_hub_btn = QPushButton("MAIL")
        self.mail_hub_btn.clicked.connect(lambda: self.open_companion_hub(1))
        sl.addWidget(self.mail_hub_btn)

        self.briefing_btn = QPushButton("BRIEFING")
        self.briefing_btn.setToolTip("Zimbabwe & Global 5-Sector News + Opt-In Email Briefing")
        self.briefing_btn.clicked.connect(self._trigger_manual_briefing)
        sl.addWidget(self.briefing_btn)

        root.addWidget(strip)

        # 1d. Update notification banner (zero emojis)
        self.update_btn = QPushButton("")
        self.update_btn.setVisible(False)
        self.update_btn.setStyleSheet(
            "background-color: #ffffff; border: none; border-radius: 0px; color: #000000; "
            "font-size: 11px; font-weight: 800; letter-spacing: 0.6px; padding: 6px 12px;"
        )
        self._latest_release_url = ""
        self.update_btn.clicked.connect(
            lambda: webbrowser.open(self._latest_release_url) if self._latest_release_url else None
        )
        root.addWidget(self.update_btn)

        # 2. Confirmation banner
        self.confirm_frame = QFrame()
        self.confirm_frame.setObjectName("confirmBanner")
        self.confirm_frame.setVisible(False)
        cl = QVBoxLayout(self.confirm_frame)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.setSpacing(8)
        self.confirm_title = QLabel("")
        self.confirm_title.setWordWrap(True)
        self.confirm_title.setStyleSheet("font-weight: 700; font-size: 13px; color: #ffffff;")
        self.confirm_hint = QLabel("")
        self.confirm_hint.setWordWrap(True)
        self.confirm_hint.setStyleSheet("font-size: 11px; color: #a3a3a3;")
        btn_row = QHBoxLayout()
        approve_btn = QPushButton("CONFIRM")
        approve_btn.setObjectName("approveBtn")
        approve_btn.clicked.connect(lambda: self._resolve_confirm(True))
        cancel_btn = QPushButton("CANCEL")
        cancel_btn.setObjectName("cancelBtn")
        cancel_btn.clicked.connect(lambda: self._resolve_confirm(False))
        btn_row.addStretch(1)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(approve_btn)
        cl.addWidget(self.confirm_title)
        cl.addWidget(self.confirm_hint)
        cl.addLayout(btn_row)

        banner_wrap = QWidget()
        bwl = QVBoxLayout(banner_wrap)
        bwl.setContentsMargins(12, 8, 12, 0)
        bwl.addWidget(self.confirm_frame)
        root.addWidget(banner_wrap)

        # 2b. Elder-Care Senior Big-Button Bar (zero emojis, pure uppercase labels)
        self.senior_bar = QFrame()
        sbl = QHBoxLayout(self.senior_bar)
        sbl.setContentsMargins(12, 6, 12, 4)
        sbl.setSpacing(6)
        for lbl, cmd in (
            ("READ SCREEN", "Read my active window aloud clearly"),
            ("CHECK SCAM", "Check my clipboard or screen for any scam or phishing red flags"),
            ("CHECK-IN", "Log a wellness check-in saying I am doing well today"),
            ("REMINDERS", "What reminders and events do I have coming up?"),
        ):
            b = QPushButton(lbl)
            b.setMinimumHeight(40)
            b.clicked.connect(lambda _c=False, c=cmd: self.engine.send_text(c))
            sbl.addWidget(b)
        self.senior_bar.setVisible(False)
        root.addWidget(self.senior_bar)

        # 3. Conversation & verified action feed
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.feed = QWidget()
        self.feed.setObjectName("feedContainer")
        self.feed_layout = QVBoxLayout(self.feed)
        self.feed_layout.setContentsMargins(14, 12, 14, 12)
        self.feed_layout.setSpacing(8)
        self.feed_layout.addStretch(1)
        self.scroll.setWidget(self.feed)
        root.addWidget(self.scroll, 1)

        self._add_info_card(
            "<b>VOICE PC CONTROL READY</b><br>"
            'Try: <i>"Play Jah Prayzah on YouTube"</i> | '
            '<i>"Open Desktop/Notes.pdf and teach me"</i> | '
            '<i>"Give me Zimbabwe sector news"</i> | '
            '<i>"Write a Word document called Proposal"</i>.<br>'
            "Global Hotkey: <b>Ctrl+Space</b> | Say <b>\"undo that\"</b> to reverse file/theme actions."
        )

        # 4. Bottom controls (Pure Typographic Labels: LISTEN / MUTED, DICTATE, GRID, Command Input, SEND)
        bottom = QFrame()
        bottom.setObjectName("bottomBar")
        bl = QHBoxLayout(bottom)
        bl.setContentsMargins(10, 10, 10, 10)
        bl.setSpacing(6)

        self.mic_btn = QPushButton("LISTEN")
        self.mic_btn.setMinimumWidth(86)
        self.mic_btn.pressed.connect(self._on_mic_btn_pressed)
        self.mic_btn.released.connect(self._on_mic_btn_released)
        bl.addWidget(self.mic_btn)

        self.dictate_btn = QPushButton("DICTATE")
        self.dictate_btn.setToolTip("Toggle continuous voice dictation into active window")
        self.dictate_btn.clicked.connect(self._toggle_dictation)
        bl.addWidget(self.dictate_btn)

        self.grid_btn = QPushButton("GRID")
        self.grid_btn.setToolTip("Toggle numbered 1-36 voice mouse grid")
        self.grid_btn.clicked.connect(self._toggle_grid)
        bl.addWidget(self.grid_btn)

        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText("Type a command or speak...")
        self.input_edit.returnPressed.connect(self._send_typed)
        bl.addWidget(self.input_edit, 1)

        send_btn = QPushButton("SEND")
        send_btn.setObjectName("sendBtn")
        send_btn.clicked.connect(self._send_typed)
        bl.addWidget(send_btn)

        root.addWidget(bottom)

        # 5. Official WALCOM TECH AI Footer
        brand_bar = QFrame()
        brand_bar.setStyleSheet("background-color: #000000; border-top: 1px solid #1f1f1f;")
        bbl = QHBoxLayout(brand_bar)
        bbl.setContentsMargins(12, 4, 12, 5)
        brand_lbl = QLabel(f"<b>{BRAND_NAME.upper()}</b> | v{__version__} | {COPYRIGHT_NOTICE.upper()}")
        brand_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_lbl.setStyleSheet("font-size: 9px; color: #737373; letter-spacing: 0.7px;")
        bbl.addWidget(brand_lbl)
        root.addWidget(brand_bar)

        self._refresh_mic_button()
        self._apply_pack_ui(self.settings.active_pack)

    def _sync_optional_services(self) -> None:
        if self.settings.remote_dashboard_enabled or self.settings.remote_internet_tunnel:
            try:
                self.phone_server.start()
            except Exception:
                pass
        if self.settings.remote_internet_tunnel and not self.anywhere_tunnel.is_active:
            try:
                self.anywhere_tunnel.start(self.phone_server.bound_port)
            except Exception:
                pass
        elif not self.settings.remote_internet_tunnel and self.anywhere_tunnel.is_active:
            self.anywhere_tunnel.stop()

        self.telegram_bridge.start_if_configured()

        self.orb.set_cam_enabled(self.settings.webcam_gestures_enabled)
        if self.settings.webcam_gestures_enabled:
            self.gesture_watcher.start()
        else:
            self.gesture_watcher.stop()

    def _apply_window_flags(self, initial: bool = False) -> None:
        flags = Qt.WindowType.Window
        if self.settings.always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        if not initial:
            self.show()

    def _position_bottom_right(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if not screen:
            return
        avail = screen.availableGeometry()
        x = avail.right() - self.width() - 20
        y = avail.bottom() - self.height() - 20
        self.move(QPoint(max(avail.left(), x), max(avail.top(), y)))

    def _startup_flow(self) -> None:
        if self._closed or not self.isVisible():
            return
        if self.settings.auto_check_updates and self.settings.update_repo:
            threading.Thread(target=self._check_updates_bg, name="walcom-updater", daemon=True).start()
        if self.settings.engine_mode in ("offline", "hybrid") and (
            self.settings.engine_mode == "offline" or self.settings.api_key
        ):
            self.engine.start()
            QTimer.singleShot(2800, self._maybe_trigger_wake_briefing)
        elif self.settings.api_key:
            self.engine.start()
            QTimer.singleShot(2800, self._maybe_trigger_wake_briefing)
        else:
            self._on_status("error", "OPEN SETTINGS TO CONFIGURE CLOUD KEY OR OFFLINE ENGINE")
            self.open_settings()

    # ── Windows Lid-Open / Laptop Wake Briefing Detection ─────────────────
    def nativeEvent(self, eventType, message):  # noqa: N802
        if sys.platform == "win32" and self._auto_start_mode and not self._closed:
            try:
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == WM_POWERBROADCAST and msg.wParam in (
                    PBT_APMRESUMEAUTOMATIC,
                    PBT_APMRESUMESUSPEND,
                ):
                    QTimer.singleShot(4500, self._maybe_trigger_wake_briefing)
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    def _maybe_trigger_wake_briefing(self) -> None:
        if self._closed or not self.settings.briefing_on_wake:
            return
        if not should_run_auto_briefing(self.settings.briefing_cooldown_hours):
            return
        if not self.engine.is_running and (self.settings.api_key or self.settings.engine_mode == "offline"):
            self.engine.start()
        self._trigger_manual_briefing()

    def _trigger_manual_briefing(self) -> None:
        if not self.engine.is_running and (self.settings.api_key or self.settings.engine_mode == "offline"):
            self.engine.start()
        country = self.settings.briefing_country or "Zimbabwe"
        self.engine.send_text(
            f"Call get_sector_news_briefing for {country} and give me a concise executive briefing "
            "on current updates in education, agriculture, finance, technology, and mining (plus unread emails if enabled)."
        )

    def _quick_upload_and_teach(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(
            self,
            "SELECT STUDY DOCUMENT TO TEACH",
            "",
            "Study Documents (*.pdf *.docx *.pptx *.txt *.md);;All Files (*.*)",
        )
        if not fp:
            return
        if not self.engine.is_running and (self.settings.api_key or self.settings.engine_mode == "offline"):
            self.engine.start()
        self.open_companion_hub(0)
        if self._hub_dialog is not None:
            self._hub_dialog.load_and_start_file(fp)

    def _on_webcam_gesture(self, gesture: str) -> None:
        self.orb.flash_gesture(gesture)
        sess = TUTOR.load_session()
        tutor_active = bool(sess and sess.active and sess.topics)

        if gesture == "PALM_HOLD":
            if self.engine.is_mic_open:
                self.engine.toggle_mute()
                self._refresh_mic_button()
        elif gesture == "SWIPE_RIGHT":
            if tutor_active:
                topic = TUTOR.step_topic(1)
                self._on_companion_changed()
                if topic is not None:
                    self.engine.send_text(f"Move to Topic {topic.index} ('{topic.title}') and teach it clearly.")
            else:
                self._quick_gate.run("media_control", {"action": "next"})
        elif gesture == "SWIPE_LEFT":
            if tutor_active:
                topic = TUTOR.step_topic(-1)
                self._on_companion_changed()
                if topic is not None:
                    self.engine.send_text(f"Go back to Topic {topic.index} ('{topic.title}') and review it.")
            else:
                self._quick_gate.run("media_control", {"action": "previous"})

    # ── slots & handlers ──────────────────────────────────────────────────
    def _on_status(self, state: str, detail: str) -> None:
        self._state = state
        self.orb.set_state(state)
        txt = (detail or state).upper()
        self.status_lbl.setText(txt)
        self.phone_server.status_text = txt
        self.power_btn.setText("STOP" if self.engine.is_running else "CONNECT")
        self._refresh_mic_button()

    def _on_levels(self, mic: float, spk: float) -> None:
        self.orb.set_levels(mic, spk)

    def _refresh_mic_button(self) -> None:
        if self.settings.mic_mode == "ptt":
            active = self.engine.is_mic_open
            self.mic_btn.setText("TALKING" if active else "HOLD TALK")
            self.mic_btn.setObjectName("micActiveBtn" if active else "micMutedBtn")
        else:
            active = self.engine.is_mic_open and self.engine.is_running
            self.mic_btn.setText("LISTEN" if active else "MUTED")
            self.mic_btn.setObjectName("micActiveBtn" if active else "micMutedBtn")
        self.mic_btn.style().unpolish(self.mic_btn)
        self.mic_btn.style().polish(self.mic_btn)

    def _on_mic_btn_pressed(self) -> None:
        if not self.engine.is_running:
            self.engine.start()
        if self.settings.mic_mode == "ptt":
            self.engine.set_ptt(True)
        else:
            self.engine.toggle_mute()
        self._refresh_mic_button()

    def _on_mic_btn_released(self) -> None:
        if self.settings.mic_mode == "ptt":
            self.engine.set_ptt(False)
            self._refresh_mic_button()

    def _on_hotkey_edge(self, pressed: bool) -> None:
        if pressed and not self.engine.is_running and self.settings.api_key:
            self.engine.start()
        self.engine.set_ptt(pressed)
        self._refresh_mic_button()

    def _toggle_power(self) -> None:
        if self.engine.is_running:
            self.engine.stop()
        else:
            if self.settings.engine_mode == "cloud" and not self.settings.api_key:
                self.open_settings()
                return
            self.engine.start()
        self.power_btn.setText("STOP" if self.engine.is_running else "CONNECT")

    def _send_typed(self) -> None:
        txt = self.input_edit.text().strip()
        if not txt:
            return
        self.input_edit.clear()
        self.engine.send_text(txt)

    def open_settings(self) -> None:
        was_running = self.engine.is_running
        dlg = SettingsDialog(self.settings, self)
        if dlg.exec():
            self.title_lbl.setText(self.settings.assistant_name.upper())
            self.setWindowTitle(f"{self.settings.assistant_name} — VOICE PC CONTROL")
            self._apply_pack_ui(self.settings.active_pack)
            self._apply_window_flags(initial=False)
            if self._auto_start_mode:
                self._sync_optional_services()
            if was_running or self.settings.api_key:
                self.engine.restart()

    # ── feed rendering (Pure Monochrome Contrast) ─────────────────────────
    def _insert_widget(self, w: QWidget) -> None:
        idx = max(0, self.feed_layout.count() - 1)
        self.feed_layout.insertWidget(idx, w)
        QTimer.singleShot(20, self._scroll_bottom)

    def _scroll_bottom(self) -> None:
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _add_info_card(self, rich_html: str) -> None:
        lbl = QLabel(rich_html)
        lbl.setWordWrap(True)
        lbl.setStyleSheet(
            "background-color: #070707; color: #a3a3a3; border: 1px solid #262626; "
            "border-radius: 6px; padding: 10px 12px; font-size: 12px;"
        )
        self._insert_widget(lbl)

    def _on_transcript(self, role: str, text: str, finished: bool) -> None:
        if not text:
            return
        bubble = self._live_bubbles.get(role)
        who = "YOU" if role == "user" else self.settings.assistant_name.upper()
        border = "#ffffff" if role == "assistant" else "#404040"
        bg = "#0a0a0a" if role == "assistant" else "#050505"
        body = (
            f'<span style="font-size:10px; font-weight:800; letter-spacing:0.8px; color:#ffffff;">{html.escape(who)}</span><br>'
            f'<span style="color:#e5e5e5;">{html.escape(text)}</span>'
        )
        if bubble is None:
            bubble = QLabel(body)
            bubble.setWordWrap(True)
            bubble.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            bubble.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            bubble.setStyleSheet(
                f"background-color: {bg}; border: 1px solid {border}; "
                "border-radius: 6px; padding: 8px 11px;"
            )
            self._live_bubbles[role] = bubble
            self._insert_widget(bubble)
        else:
            bubble.setText(body)
            self._scroll_bottom()

        if finished:
            self._live_bubbles.pop(role, None)
            self.phone_server.record_feed(who, text)
            if role == "assistant":
                self.telegram_bridge.send_reply(text)

    def _on_tool_event(self, name: str, _args: dict, result: dict) -> None:
        status = str(result.get("status", "unverified")).lower()
        msg = str(result.get("message", ""))
        badge_map = {
            "done": ("VERIFIED", "#ffffff", "#0b0b0b"),
            "unverified": ("UNVERIFIED", "#d4d4d4", "#080808"),
            "failed": ("FAILED", "#ffffff", "#121212"),
            "ask": ("CLARIFY", "#e5e5e5", "#090909"),
        }
        tag, fg, bg = badge_map.get(status, badge_map["unverified"])
        card = QLabel(
            f'<span style="color:{fg}; font-weight:800; font-size:10px; letter-spacing:0.8px;">[{tag}]</span> '
            f'<span style="color:#8a8a8a; font-size:10px;">{html.escape(name.upper())}</span><br>'
            f'<span style="color:#e5e5e5; font-size:12px;">{html.escape(msg)}</span>'
        )
        card.setWordWrap(True)
        card.setStyleSheet(
            f"background-color: {bg}; border-left: 3px solid {fg}; border-top: 1px solid #1f1f1f; "
            "border-right: 1px solid #1f1f1f; border-bottom: 1px solid #1f1f1f; "
            "border-radius: 4px; padding: 7px 10px;"
        )
        self._insert_widget(card)
        self.phone_server.record_feed(f"[{tag}] {name}", msg)

    def _on_confirm(self, req: ConfirmRequest | None) -> None:
        self._active_confirm = req
        self.phone_server.confirm_prompt = req.prompt if req else ""
        if req is None:
            self.confirm_frame.setVisible(False)
            return
        self.confirm_frame.setObjectName(
            "confirmCriticalBanner" if req.risk >= Risk.CRITICAL else "confirmBanner"
        )
        self.confirm_frame.style().unpolish(self.confirm_frame)
        self.confirm_frame.style().polish(self.confirm_frame)
        self.confirm_title.setText(f"CONFIRMATION REQUIRED: {req.prompt}")
        self.confirm_hint.setText(
            f'Say "{req.spoken_phrase}" out loud, say "cancel", or click CONFIRM / CANCEL:'
        )
        self.confirm_frame.setVisible(True)
        self.raise_()

    def _resolve_confirm(self, approved: bool) -> None:
        if self._active_confirm is not None:
            self._active_confirm.resolve(approved)

    def _on_grid_state(self, visible: bool, bounds: object) -> None:
        self.grid_overlay.apply_state(visible, bounds)  # type: ignore[arg-type]

    def _toggle_grid(self) -> None:
        if GRID.visible:
            GRID.hide()
        else:
            GRID.show_full()

    def _on_dictation_state(self, enabled: bool) -> None:
        self.dictate_btn.setObjectName("dictateActiveBtn" if enabled else "")
        self.dictate_btn.style().unpolish(self.dictate_btn)
        self.dictate_btn.style().polish(self.dictate_btn)
        self.engine._refresh_listening_status()

    def _toggle_dictation(self) -> None:
        DICTATION.set_enabled(not DICTATION.enabled)

    def open_companion_hub(self, tab: int = 0) -> None:
        if self._hub_dialog is None:
            self._hub_dialog = CompanionHubDialog(
                initial_tab=tab,
                on_voice_prompt=self.engine.send_text,
                parent=self,
            )
        else:
            self._hub_dialog.tabs.setCurrentIndex(tab)
            self._hub_dialog.refresh_all()
        self._hub_dialog.show()
        self._hub_dialog.raise_()
        self._hub_dialog.activateWindow()

    def _on_companion_changed(self) -> None:
        if self._hub_dialog is not None and self._hub_dialog.isVisible():
            self._hub_dialog.refresh_all()

    def _on_routine_fired(self, routine: Routine) -> None:
        if routine.action_kind == "say":
            self._on_tool_event(
                "reminder",
                {"name": routine.name},
                {"status": "done", "message": f"REMINDER: {routine.payload}"},
            )
            _speak_local_notice(f"Reminder: {routine.payload}")
        elif routine.action_kind == "do":
            self._on_tool_event(
                "routine",
                {"name": routine.name},
                {"status": "done", "message": f"Running scheduled routine: {routine.name}"},
            )
            self.engine.send_text(routine.payload)
        elif routine.action_kind == "research":
            t = RESEARCH.start_research(routine.payload, budget_minutes=3.0)
            self._on_tool_event(
                "routine_research",
                {"name": routine.name},
                {"status": "done", "message": f"Started scheduled research '{t.topic}' (task {t.id})."},
            )

    def _on_research_done(self, task: ResearchTask) -> None:
        msg = f"Report ready for '{task.topic}': {task.summary}"
        if task.report_path:
            msg += f" (Saved to {task.report_path})"
        self._on_tool_event("deep_research", {"id": task.id}, {"status": "done", "message": msg})
        if self.settings.speak_confirmations:
            _speak_local_notice(f"Your research report on {task.topic} is ready.")

    def _check_updates_bg(self) -> None:
        try:
            info = check_github_release(self.settings.update_repo)
            if info.available:
                url = info.release_url or f"https://github.com/{self.settings.update_repo}/releases"
                self._bridge.update_found.emit(info.latest_version, url)
        except Exception:
            pass

    def _on_update_found(self, latest_ver: str, url: str) -> None:
        self._latest_release_url = url
        self.update_btn.setText(f"UPDATE AVAILABLE: WALCOM v{latest_ver} — CLICK TO DOWNLOAD")
        self.update_btn.setVisible(True)

    def _apply_pack_ui(self, pack: str) -> None:
        pk = (pack or "general").lower()
        self.settings.active_pack = pk
        self.setStyleSheet(HIGH_CONTRAST_STYLESHEET if pk == "accessibility" else STYLESHEET)
        self.senior_bar.setVisible(pk == "elder_care")
        if pk == "elder_care" and self.height() < 650:
            self.resize(max(self.width(), 490), 650)

    def engine_send_from_remote(self, txt: str) -> None:
        if not self.engine.is_running and (self.settings.api_key or self.settings.engine_mode == "offline"):
            self.engine.start()
        self.engine.send_text(txt)

    def open_phone_remote(self) -> None:
        if self._phone_dialog is None:
            self._phone_dialog = PhoneCompanionDialog(self.phone_server, self.anywhere_tunnel, self)
        self._phone_dialog.show()
        self._phone_dialog.raise_()
        self._phone_dialog.activateWindow()

    def _make_tray_icon(self) -> QIcon:
        pm = QPixmap(32, 32)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor("#000000"))
        p.setPen(QPen(QColor("#ffffff"), 2))
        p.drawEllipse(3, 3, 26, 26)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(12, 12, 8, 8)
        p.end()
        return QIcon(pm)

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        icon = self._make_tray_icon()
        self.setWindowIcon(icon)
        tray = QSystemTrayIcon(icon, self)
        tray.setToolTip("WALCOM — VOICE PC CONTROL")
        menu = QMenu()
        act_show = QAction("SHOW WALCOM", self)
        act_show.triggered.connect(self._restore_from_tray)
        act_mute = QAction("MUTE / UNMUTE MIC", self)
        act_mute.triggered.connect(lambda: (self.engine.toggle_mute(), self._refresh_mic_button()))
        act_phone = QAction("REMOTE CONTROL (QR / TUNNEL)", self)
        act_phone.triggered.connect(self.open_phone_remote)
        act_quit = QAction("QUIT WALCOM", self)
        act_quit.triggered.connect(self.shutdown_app)
        menu.addAction(act_show)
        menu.addAction(act_mute)
        menu.addAction(act_phone)
        menu.addSeparator()
        menu.addAction(act_quit)
        tray.setContextMenu(menu)
        tray.activated.connect(
            lambda reason: self._restore_from_tray()
            if reason == QSystemTrayIcon.ActivationReason.Trigger
            else None
        )
        tray.show()
        self._tray = tray

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def shutdown_app(self) -> None:
        self._force_quit = True
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def closeEvent(self, ev) -> None:
        if (
            not self._force_quit
            and self.settings.minimize_to_tray
            and self._tray is not None
            and self._tray.isVisible()
        ):
            ev.ignore()
            self.hide()
            return
        self._closed = True
        ROUTINES.stop()
        ROUTINES.set_handlers(None, None)
        RESEARCH.set_handlers(None, None)
        TUTOR.set_listener(None)
        EMAILS.set_listener(None)
        set_pack_listener(None)
        GRID.set_listener(None)
        DICTATION.set_listener(None)
        self.gesture_watcher.stop()
        self.telegram_bridge.stop()
        self.anywhere_tunnel.stop()
        self.phone_server.stop()
        if self._tray is not None:
            self._tray.hide()
        if self._phone_dialog is not None:
            self._phone_dialog.close()
        if self._hub_dialog is not None:
            self._hub_dialog.close()
        self.grid_overlay.close()
        self.hotkey.stop()
        self.engine.stop()
        super().closeEvent(ev)
