"""Monochrome QR-Code Phone & Anywhere-Internet Remote Dialog for WALCOM."""
from __future__ import annotations

import qrcode
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from ..remote import PhoneDashboardServer, detect_lan_ip
from ..tunnel import AnywhereTunnel


def render_qr_pixmap(data: str, size_px: int = 220) -> QPixmap:
    qr = qrcode.QRCode(border=2, box_size=8)
    qr.add_data(data)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    n = max(1, len(matrix))

    pm = QPixmap(size_px, size_px)
    pm.fill(QColor("#ffffff"))
    p = QPainter(pm)
    cell = size_px / n
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#000000"))
    for r, row in enumerate(matrix):
        for c, dark in enumerate(row):
            if dark:
                p.drawRect(
                    round(c * cell),
                    round(r * cell),
                    max(1, round(cell + 0.5)),
                    max(1, round(cell + 0.5)),
                )
    p.end()
    return pm


class _TunnelSignals(QObject):
    updated = Signal(str)


class PhoneCompanionDialog(QDialog):
    def __init__(
        self,
        server: PhoneDashboardServer,
        tunnel: AnywhereTunnel | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.server = server
        self.tunnel = tunnel or AnywhereTunnel()
        self._sig = _TunnelSignals()
        self._sig.updated.connect(self._on_tunnel_msg)
        self._tunnel_note = ""

        self.setWindowTitle("WALCOM — REMOTE CONTROL")
        self.setFixedWidth(400)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        title = QLabel("REMOTE PC & WORD / EMAIL STUDIO")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 14px; font-weight: 700; letter-spacing: 1px;")
        lay.addWidget(title)

        sub = QLabel(
            "Scan on Local Wi-Fi, or enable INTERNET TUNNEL to control WALCOM, "
            "write Word documents, and forward emails from anywhere online:"
        )
        sub.setWordWrap(True)
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setStyleSheet("font-size: 11px; color: #a3a3a3;")
        lay.addWidget(sub)

        self.qr_lbl = QLabel()
        self.qr_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.qr_lbl)

        self.pin_lbl = QLabel("")
        self.pin_lbl.setWordWrap(True)
        self.pin_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pin_lbl.setStyleSheet(
            "background-color: #080808; border: 1px solid #404040; border-radius: 6px; "
            "padding: 10px; font-size: 12px; color: #ffffff;"
        )
        self.pin_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.pin_lbl)

        self.tunnel_btn = QPushButton("ENABLE INTERNET TUNNEL")
        self.tunnel_btn.clicked.connect(self._toggle_tunnel)
        lay.addWidget(self.tunnel_btn)

        btn_row = QHBoxLayout()
        self.toggle_btn = QPushButton("")
        self.toggle_btn.clicked.connect(self._toggle_server)
        close_btn = QPushButton("CLOSE")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(self.toggle_btn)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

        if not self.server.is_running:
            try:
                self.server.start()
            except Exception:
                pass
        self._refresh()

    def _on_tunnel_msg(self, msg: str) -> None:
        self._tunnel_note = msg
        self._refresh()

    def _toggle_tunnel(self) -> None:
        if self.tunnel.is_active:
            self.tunnel.stop()
            self._tunnel_note = ""
            self._refresh()
            return
        if not self.server.is_running:
            self.server.start()
        self._tunnel_note = "STARTING ENCRYPTED HTTPS TUNNEL..."
        self._refresh()
        self.tunnel.start(
            self.server.bound_port,
            on_ready=lambda url: self._sig.updated.emit(f"ONLINE: {url}"),
            on_status=lambda st: self._sig.updated.emit(st),
        )

    def _toggle_server(self) -> None:
        if self.server.is_running:
            self.tunnel.stop()
            self._tunnel_note = ""
            self.server.stop()
        else:
            self.server.start()
        self._refresh()

    def _refresh(self) -> None:
        if self.server.is_running:
            pub = self.tunnel.public_base_url if self.tunnel.is_active else ""
            pair_url = self.server.pairing_url(public_base=pub)
            self.qr_lbl.setPixmap(render_qr_pixmap(pair_url, 220))
            lan_base = f"http://{detect_lan_ip()}:{self.server.bound_port}"
            extra = ""
            if pub:
                extra = f"<br><b>INTERNET HTTPS:</b> {pub}"
            elif self._tunnel_note:
                extra = f"<br><b>TUNNEL:</b> {self._tunnel_note}"
            self.pin_lbl.setText(
                f"<b>STATUS:</b> ONLINE<br>"
                f"<b>LOCAL WI-FI:</b> {lan_base}{extra}<br>"
                f"<b>6-DIGIT PIN:</b> <span style='color:#ffffff;font-size:16px;font-weight:700;letter-spacing:2px;'>{self.server.pin}</span>"
            )
            self.toggle_btn.setText("STOP REMOTE")
            self.toggle_btn.setObjectName("cancelBtn")
            self.tunnel_btn.setText(
                "STOP INTERNET TUNNEL" if self.tunnel.is_active else "ENABLE INTERNET TUNNEL"
            )
            self.tunnel_btn.setEnabled(True)
        else:
            pm = QPixmap(220, 220)
            pm.fill(QColor("#0a0a0a"))
            self.qr_lbl.setPixmap(pm)
            self.pin_lbl.setText("<b>STATUS:</b> OFFLINE — CLICK START REMOTE TO PAIR.")
            self.toggle_btn.setText("START REMOTE")
            self.toggle_btn.setObjectName("micActiveBtn")
            self.tunnel_btn.setText("ENABLE INTERNET TUNNEL")
            self.tunnel_btn.setEnabled(False)
        self.toggle_btn.style().unpolish(self.toggle_btn)
        self.toggle_btn.style().polish(self.toggle_btn)
