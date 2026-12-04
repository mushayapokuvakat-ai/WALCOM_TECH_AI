"""QR-Code Phone Pairing Dialog for WALCOM (renders QR matrix directly via QPainter)."""
from __future__ import annotations

import qrcode
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from ..remote import PhoneDashboardServer, detect_lan_ip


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
    p.setBrush(QColor("#0b1120"))
    for r, row in enumerate(matrix):
        for c, dark in enumerate(row):
            if dark:
                p.drawRect(round(c * cell), round(r * cell), max(1, round(cell + 0.5)), max(1, round(cell + 0.5)))
    p.end()
    return pm


class PhoneCompanionDialog(QDialog):
    def __init__(self, server: PhoneDashboardServer, parent=None) -> None:
        super().__init__(parent)
        self.server = server
        self.setWindowTitle("WALCOM — Phone Companion Remote")
        self.setFixedWidth(360)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        title = QLabel("Control WALCOM from Your Phone")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 15px; font-weight: 700;")
        lay.addWidget(title)

        sub = QLabel("Connect your phone to the same Wi-Fi and scan the QR code below:")
        sub.setWordWrap(True)
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setStyleSheet("font-size: 12px; color: #94a3b8;")
        lay.addWidget(sub)

        self.qr_lbl = QLabel()
        self.qr_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.qr_lbl)

        self.pin_lbl = QLabel("")
        self.pin_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pin_lbl.setStyleSheet(
            "background-color: #162033; border: 1px solid #26334d; border-radius: 8px; "
            "padding: 8px; font-size: 13px;"
        )
        self.pin_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.pin_lbl)

        btn_row = QHBoxLayout()
        self.toggle_btn = QPushButton("")
        self.toggle_btn.clicked.connect(self._toggle_server)
        close_btn = QPushButton("Close")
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

    def _toggle_server(self) -> None:
        if self.server.is_running:
            self.server.stop()
        else:
            self.server.start()
        self._refresh()

    def _refresh(self) -> None:
        if self.server.is_running:
            url = self.server.pairing_url()
            self.qr_lbl.setPixmap(render_qr_pixmap(url, 220))
            base = f"http://{detect_lan_ip()}:{self.server.bound_port}"
            self.pin_lbl.setText(
                f"<b>Status:</b> Online<br>"
                f"<b>Address:</b> {base}<br>"
                f"<b>6-Digit PIN:</b> <span style='color:#38bdf8;font-size:16px;font-weight:700;'>{self.server.pin}</span>"
            )
            self.toggle_btn.setText("Stop Remote")
            self.toggle_btn.setObjectName("cancelBtn")
        else:
            pm = QPixmap(220, 220)
            pm.fill(QColor("#1e293b"))
            self.qr_lbl.setPixmap(pm)
            self.pin_lbl.setText("<b>Status:</b> Offline — click Start Remote to pair your phone.")
            self.toggle_btn.setText("Start Remote")
            self.toggle_btn.setObjectName("micActiveBtn")
        self.toggle_btn.style().unpolish(self.toggle_btn)
        self.toggle_btn.style().polish(self.toggle_btn)
