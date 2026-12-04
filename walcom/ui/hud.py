"""WALCOM Desktop Command HUD (PySide6).

Bridges background threads (Gemini Live engine + global hotkey) onto the Qt
main thread strictly via Signal emissions so UI updates are 100% thread-safe.
"""
from __future__ import annotations

import html
import threading
import webbrowser

from PySide6.QtCore import QObject, QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QGuiApplication, QIcon, QPainter, QPaintEvent, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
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
from ..dictation import DICTATION
from ..engine.hybrid_engine import HybridEngine
from ..engine.live_session import EngineCallbacks, _speak_local_notice
from ..hotkey import GlobalHotkey
from ..remote import PhoneDashboardServer
from ..research import RESEARCH, ResearchTask
from ..routines import ROUTINES, Routine
from ..safety import ConfirmRequest, Gate
from ..settings import Settings
from ..tools.base import Risk, load_all_tools
from ..tools.grid import GRID
from ..tools.verticals import set_pack_listener
from ..updater import check_github_release
from .companion_panels import CompanionHubDialog
from .mouse_grid import MouseGridOverlay
from .phone_dialog import PhoneCompanionDialog
from .settings_dialog import SettingsDialog

STYLESHEET = """
QMainWindow, QDialog {
    background-color: #0b1120;
    color: #e2e8f0;
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
}
QLabel {
    color: #e2e8f0;
}
QScrollArea {
    background: transparent;
    border: none;
}
#feedContainer {
    background: transparent;
}
#headerBar {
    background-color: #111827;
    border-bottom: 1px solid #1e293b;
}
#bottomBar {
    background-color: #111827;
    border-top: 1px solid #1e293b;
}
QLineEdit, QComboBox {
    background-color: #1e293b;
    color: #f8fafc;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 7px 10px;
    selection-background-color: #2563eb;
}
QLineEdit:focus, QComboBox:focus {
    border-color: #38bdf8;
}
QPushButton {
    background-color: #1e293b;
    color: #f1f5f9;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 7px 12px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #334155;
}
QPushButton:pressed {
    background-color: #0f172a;
}
#micActiveBtn {
    background-color: #059669;
    border-color: #10b981;
    color: #ffffff;
}
#micActiveBtn:hover {
    background-color: #10b981;
}
#micMutedBtn {
    background-color: #334155;
    border-color: #475569;
    color: #cbd5e1;
}
#dictateActiveBtn {
    background-color: #7c3aed;
    border-color: #a78bfa;
    color: #ffffff;
}
#dictateActiveBtn:hover {
    background-color: #8b5cf6;
}
#sendBtn {
    background-color: #2563eb;
    border-color: #3b82f6;
    color: #ffffff;
}
#sendBtn:hover {
    background-color: #3b82f6;
}
#confirmBanner {
    background-color: #1e1b4b;
    border: 1px solid #6366f1;
    border-radius: 10px;
}
#confirmCriticalBanner {
    background-color: #450a0a;
    border: 1px solid #ef4444;
    border-radius: 10px;
}
#approveBtn {
    background-color: #16a34a;
    border-color: #22c55e;
    color: #ffffff;
}
#cancelBtn {
    background-color: #dc2626;
    border-color: #ef4444;
    color: #ffffff;
}
QCheckBox {
    color: #cbd5e1;
    spacing: 8px;
}
"""

HIGH_CONTRAST_STYLESHEET = STYLESHEET + """
QMainWindow, QDialog, #headerBar, #bottomBar {
    background-color: #000000;
    color: #ffffff;
    font-size: 15px;
    font-weight: 600;
}
QLabel { color: #fef08a; font-size: 15px; }
QLineEdit, QComboBox, QPushButton {
    background-color: #000000;
    color: #ffffff;
    border: 2px solid #facc15;
    font-size: 15px;
    padding: 9px 13px;
}
"""

STATE_COLORS = {
    "listening": QColor("#10b981"),     # emerald
    "speaking": QColor("#38bdf8"),      # sky blue
    "thinking": QColor("#f59e0b"),      # amber
    "connecting": QColor("#818cf8"),    # indigo
    "muted": QColor("#64748b"),         # slate
    "disconnected": QColor("#475569"),  # dark slate
    "error": QColor("#ef4444"),         # red
}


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


class PulseOrb(QWidget):
    """Animated status & live audio-level orb."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(36, 36)
        self._state = "disconnected"
        self._level = 0.0
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(40)

    def set_state(self, state: str) -> None:
        self._state = state
        self.update()

    def set_levels(self, mic: float, spk: float) -> None:
        target = max(mic, spk) * 4.5
        self._level = self._level * 0.55 + min(1.0, target) * 0.45
        self.update()

    def _tick(self) -> None:
        if self._state in ("connecting", "thinking", "listening", "speaking"):
            self._phase = (self._phase + 0.14) % 6.283
            self.update()

    def paintEvent(self, _ev: QPaintEvent) -> None:
        import math

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        base = STATE_COLORS.get(self._state, STATE_COLORS["disconnected"])
        cx, cy = self.width() / 2.0, self.height() / 2.0

        pulse = 0.15 * (0.5 + 0.5 * math.sin(self._phase)) if self._state != "disconnected" else 0.0
        halo_r = min(17.0, 10.0 + (self._level * 7.0) + (pulse * 6.0))

        halo = QColor(base)
        halo.setAlpha(75)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QRectF(cx - halo_r, cy - halo_r, halo_r * 2, halo_r * 2))

        ring = QColor(base)
        ring.setAlpha(180)
        p.setPen(QPen(ring, 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(cx - 11, cy - 11, 22, 22))

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(base)
        core_r = 6.5 + self._level * 2.5
        p.drawEllipse(QRectF(cx - core_r, cy - core_r, core_r * 2, core_r * 2))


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
        self._hub_dialog: CompanionHubDialog | None = None
        self._phone_dialog: PhoneCompanionDialog | None = None
        self._tray: QSystemTrayIcon | None = None
        self.grid_overlay = MouseGridOverlay()
        GRID.set_listener(lambda vis, rect: self._bridge.grid_state.emit(vis, rect))
        DICTATION.set_listener(lambda en: self._bridge.dictation_state.emit(en))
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
            if self.settings.remote_dashboard_enabled:
                try:
                    self.phone_server.start()
                except Exception:
                    pass
        self.hotkey.start()

        # Auto-connect on launch if key exists; otherwise open Settings right away
        if auto_start:
            ROUTINES.start()
            QTimer.singleShot(200, self._startup_flow)

    # ── UI construction ───────────────────────────────────────────────────
    def _build_ui(self) -> None:
        self.setStyleSheet(STYLESHEET)
        self.setWindowTitle(f"{self.settings.assistant_name} — Voice PC Control")
        self.resize(430, 560)
        self.setMinimumSize(360, 420)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 1. Header bar
        header = QFrame()
        header.setObjectName("headerBar")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(14, 10, 14, 10)
        hl.setSpacing(10)

        self.orb = PulseOrb()
        hl.addWidget(self.orb)

        titles = QVBoxLayout()
        titles.setSpacing(1)
        self.title_lbl = QLabel(f"{self.settings.assistant_name}™")
        self.title_lbl.setStyleSheet("font-size: 15px; font-weight: 700; letter-spacing: 0.6px;")
        self.brand_sub_lbl = QLabel(BRAND_NAME)
        self.brand_sub_lbl.setStyleSheet("font-size: 9px; font-weight: 700; color: #38bdf8; letter-spacing: 1.1px;")
        self.status_lbl = QLabel("Ready")
        self.status_lbl.setStyleSheet("font-size: 11px; color: #94a3b8;")
        titles.addWidget(self.title_lbl)
        titles.addWidget(self.brand_sub_lbl)
        titles.addWidget(self.status_lbl)
        hl.addLayout(titles, 1)

        self.power_btn = QPushButton("Stop")
        self.power_btn.setFixedWidth(72)
        self.power_btn.clicked.connect(self._toggle_power)
        hl.addWidget(self.power_btn)

        self.phone_btn = QPushButton("📱")
        self.phone_btn.setToolTip("Pair Phone Companion Remote (QR Code)")
        self.phone_btn.setFixedWidth(36)
        self.phone_btn.clicked.connect(self.open_phone_remote)
        hl.addWidget(self.phone_btn)

        self.hub_btn = QPushButton("🧠")
        self.hub_btn.setToolTip("Memory, Routines & Research Reports")
        self.hub_btn.setFixedWidth(38)
        self.hub_btn.clicked.connect(lambda: self.open_companion_hub(0))
        hl.addWidget(self.hub_btn)

        self.settings_btn = QPushButton("⚙")
        self.settings_btn.setToolTip("Settings")
        self.settings_btn.setFixedWidth(38)
        self.settings_btn.clicked.connect(self.open_settings)
        hl.addWidget(self.settings_btn)

        root.addWidget(header)

        # 1b. Update notification banner (shown automatically when a newer GitHub Release exists)
        self.update_btn = QPushButton("")
        self.update_btn.setVisible(False)
        self.update_btn.setStyleSheet(
            "background-color: #1d4ed8; border: none; border-radius: 0px; color: #ffffff; "
            "font-size: 12px; font-weight: 700; padding: 6px 12px;"
        )
        self._latest_release_url = ""
        self.update_btn.clicked.connect(lambda: webbrowser.open(self._latest_release_url) if self._latest_release_url else None)
        root.addWidget(self.update_btn)

        # 2. Confirmation banner (hidden unless a sensitive/critical tool waits)
        self.confirm_frame = QFrame()
        self.confirm_frame.setObjectName("confirmBanner")
        self.confirm_frame.setVisible(False)
        cl = QVBoxLayout(self.confirm_frame)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.setSpacing(8)
        self.confirm_title = QLabel("")
        self.confirm_title.setWordWrap(True)
        self.confirm_title.setStyleSheet("font-weight: 700; font-size: 13px;")
        self.confirm_hint = QLabel("")
        self.confirm_hint.setWordWrap(True)
        self.confirm_hint.setStyleSheet("font-size: 12px; color: #cbd5e1;")
        btn_row = QHBoxLayout()
        approve_btn = QPushButton("Confirm")
        approve_btn.setObjectName("approveBtn")
        approve_btn.clicked.connect(lambda: self._resolve_confirm(True))
        cancel_btn = QPushButton("Cancel")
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

        # 2b. Elder-Care Senior Big-Button Bar (shown automatically in 'elder_care' pack)
        self.senior_bar = QFrame()
        sbl = QHBoxLayout(self.senior_bar)
        sbl.setContentsMargins(12, 6, 12, 4)
        sbl.setSpacing(6)
        for lbl, cmd in (
            ("📖 Read Screen", "Read my active window aloud clearly"),
            ("🛡 Check Scam", "Check my clipboard or screen for any scam or phishing red flags"),
            ("💚 Check-In", "Log a wellness check-in saying I am doing well today"),
            ("🔔 Reminders", "What reminders and events do I have coming up?"),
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
            "Control your whole PC by voice — e.g. "
            '<i>"Click Save"</i>, <i>"Show mouse grid"</i>, '
            '<i>"Describe my screen"</i>, <i>"Start dictation"</i>, or '
            '<i>"Switch Windows to dark mode"</i>.<br>'
            "Shortcut: <b>Ctrl+Space</b> from any app · Say <b>\"undo that\"</b> to reverse changes."
        )

        # 4. Bottom controls (Mic + Dictate + Grid + text input)
        bottom = QFrame()
        bottom.setObjectName("bottomBar")
        bl = QHBoxLayout(bottom)
        bl.setContentsMargins(10, 10, 10, 10)
        bl.setSpacing(6)

        self.mic_btn = QPushButton("🎤 Mic")
        self.mic_btn.setMinimumWidth(96)
        self.mic_btn.pressed.connect(self._on_mic_btn_pressed)
        self.mic_btn.released.connect(self._on_mic_btn_released)
        bl.addWidget(self.mic_btn)

        self.dictate_btn = QPushButton("✍")
        self.dictate_btn.setToolTip("Toggle Dictation Mode (type continuously into active app)")
        self.dictate_btn.setFixedWidth(36)
        self.dictate_btn.clicked.connect(self._toggle_dictation)
        bl.addWidget(self.dictate_btn)

        self.grid_btn = QPushButton("#")
        self.grid_btn.setToolTip("Show / Hide numbered Voice Mouse Grid (1–36)")
        self.grid_btn.setFixedWidth(34)
        self.grid_btn.clicked.connect(self._toggle_grid)
        bl.addWidget(self.grid_btn)

        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText("Type a command or speak…")
        self.input_edit.returnPressed.connect(self._send_typed)
        bl.addWidget(self.input_edit, 1)

        send_btn = QPushButton("Send")
        send_btn.setObjectName("sendBtn")
        send_btn.clicked.connect(self._send_typed)
        bl.addWidget(send_btn)

        root.addWidget(bottom)

        # 5. Official WALCOM TECH AI™ Brand Banner / Footer
        brand_bar = QFrame()
        brand_bar.setStyleSheet("background-color: #080d1a; border-top: 1px solid #1e293b;")
        bbl = QHBoxLayout(brand_bar)
        bbl.setContentsMargins(12, 4, 12, 5)
        brand_lbl = QLabel(f"<b>{BRAND_NAME}</b> · v{__version__} · {COPYRIGHT_NOTICE}")
        brand_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_lbl.setStyleSheet("font-size: 10px; color: #64748b; letter-spacing: 0.4px;")
        bbl.addWidget(brand_lbl)
        root.addWidget(brand_bar)

        self._refresh_mic_button()
        self._apply_pack_ui(self.settings.active_pack)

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
        elif self.settings.api_key:
            self.engine.start()
        else:
            self._on_status("error", "Add your Gemini API key or switch Engine to Offline in ⚙ Settings.")
            self.open_settings()

    # ── slots & handlers ──────────────────────────────────────────────────
    def _on_status(self, state: str, detail: str) -> None:
        self._state = state
        self.orb.set_state(state)
        txt = detail or state.capitalize()
        self.status_lbl.setText(txt)
        self.phone_server.status_text = txt
        self.power_btn.setText("Stop" if self.engine.is_running else "Connect")
        self._refresh_mic_button()

    def _on_levels(self, mic: float, spk: float) -> None:
        self.orb.set_levels(mic, spk)

    def _refresh_mic_button(self) -> None:
        if self.settings.mic_mode == "ptt":
            active = self.engine.is_mic_open
            self.mic_btn.setText("🎙 Talking…" if active else "🎙 Hold Talk")
            self.mic_btn.setObjectName("micActiveBtn" if active else "micMutedBtn")
        else:
            active = self.engine.is_mic_open and self.engine.is_running
            self.mic_btn.setText("🎤 Listening" if active else "🔇 Muted")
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
        self.power_btn.setText("Stop" if self.engine.is_running else "Connect")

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
            self.title_lbl.setText(self.settings.assistant_name)
            self.setWindowTitle(f"{self.settings.assistant_name} — Voice PC Control")
            self._apply_pack_ui(self.settings.active_pack)
            self._apply_window_flags(initial=False)
            if was_running or self.settings.api_key:
                self.engine.restart()

    # ── feed rendering ────────────────────────────────────────────────────
    def _insert_widget(self, w: QWidget) -> None:
        # Insert right above the bottom stretch item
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
            "background-color: #131c31; color: #94a3b8; border: 1px solid #1e293b; "
            "border-radius: 10px; padding: 10px 12px; font-size: 12px;"
        )
        self._insert_widget(lbl)

    def _on_transcript(self, role: str, text: str, finished: bool) -> None:
        if not text:
            return
        bubble = self._live_bubbles.get(role)
        who = "You" if role == "user" else self.settings.assistant_name
        accent = "#38bdf8" if role == "assistant" else "#a7f3d0"
        bg = "#162033" if role == "assistant" else "#1e293b"
        body = (
            f'<span style="font-size:11px; font-weight:700; color:{accent};">{html.escape(who)}</span><br>'
            f"{html.escape(text)}"
        )
        if bubble is None:
            bubble = QLabel(body)
            bubble.setWordWrap(True)
            bubble.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            bubble.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            bubble.setStyleSheet(
                f"background-color: {bg}; border: 1px solid #26334d; "
                "border-radius: 10px; padding: 8px 11px;"
            )
            self._live_bubbles[role] = bubble
            self._insert_widget(bubble)
        else:
            bubble.setText(body)
            self._scroll_bottom()

        if finished:
            self._live_bubbles.pop(role, None)
            self.phone_server.record_feed(who, text)

    def _on_tool_event(self, name: str, _args: dict, result: dict) -> None:
        status = str(result.get("status", "unverified")).lower()
        msg = str(result.get("message", ""))
        badge_map = {
            "done": ("✓ VERIFIED", "#10b981", "#064e3b"),
            "unverified": ("~ UNVERIFIED", "#f59e0b", "#451a03"),
            "failed": ("✕ FAILED", "#ef4444", "#450a0a"),
            "ask": ("? CLARIFY", "#60a5fa", "#172554"),
        }
        tag, fg, bg = badge_map.get(status, badge_map["unverified"])
        card = QLabel(
            f'<span style="color:{fg}; font-weight:700; font-size:11px;">{tag}</span> '
            f'<span style="color:#94a3b8; font-size:11px;">· {html.escape(name)}</span><br>'
            f'<span style="color:#e2e8f0; font-size:12px;">{html.escape(msg)}</span>'
        )
        card.setWordWrap(True)
        card.setStyleSheet(
            f"background-color: {bg}; border-left: 3px solid {fg}; "
            "border-radius: 7px; padding: 7px 10px;"
        )
        self._insert_widget(card)
        self.phone_server.record_feed(f"{tag} · {name}", msg)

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
        self.confirm_title.setText(f"⚠ {req.prompt}")
        self.confirm_hint.setText(
            f'Say "{req.spoken_phrase}" out loud, say "cancel", or click a button below:'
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
            self._hub_dialog = CompanionHubDialog(initial_tab=tab, parent=self)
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
                {"status": "done", "message": f"🔔 {routine.payload}"},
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
        self.update_btn.setText(f"🚀 WALCOM™ v{latest_ver} is available — Click to download update")
        self.update_btn.setVisible(True)

    def _apply_pack_ui(self, pack: str) -> None:
        pk = (pack or "general").lower()
        self.settings.active_pack = pk
        self.setStyleSheet(HIGH_CONTRAST_STYLESHEET if pk == "accessibility" else STYLESHEET)
        self.senior_bar.setVisible(pk == "elder_care")
        if pk == "elder_care" and self.height() < 610:
            self.resize(max(self.width(), 470), 610)

    def engine_send_from_remote(self, txt: str) -> None:
        self.engine.send_text(txt)

    def open_phone_remote(self) -> None:
        if self._phone_dialog is None:
            self._phone_dialog = PhoneCompanionDialog(self.phone_server, self)
        self._phone_dialog.show()
        self._phone_dialog.raise_()
        self._phone_dialog.activateWindow()

    def _make_tray_icon(self) -> QIcon:
        pm = QPixmap(32, 32)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor("#10b981"))
        p.setPen(QPen(QColor("#38bdf8"), 2))
        p.drawEllipse(3, 3, 26, 26)
        p.end()
        return QIcon(pm)

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        icon = self._make_tray_icon()
        self.setWindowIcon(icon)
        tray = QSystemTrayIcon(icon, self)
        tray.setToolTip("WALCOM — Voice PC Assistant")
        menu = QMenu()
        act_show = QAction("Show WALCOM", self)
        act_show.triggered.connect(self._restore_from_tray)
        act_mute = QAction("Mute / Unmute Mic", self)
        act_mute.triggered.connect(lambda: (self.engine.toggle_mute(), self._refresh_mic_button()))
        act_phone = QAction("Phone Remote (QR)", self)
        act_phone.triggered.connect(self.open_phone_remote)
        act_quit = QAction("Quit WALCOM", self)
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
        set_pack_listener(None)
        GRID.set_listener(None)
        DICTATION.set_listener(None)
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
