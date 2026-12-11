"""Click-through translucent numbered mouse grid overlay (Pure Monochrome White-on-Black)."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QWidget

from ..tools.grid import COLS, ROWS, GridRect


class MouseGridOverlay(QWidget):
    """Draws cells 1..36 over the full screen or a zoomed sub-rectangle."""

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self._bounds = GridRect(0, 0, 1920, 1080)

    def apply_state(self, visible: bool, bounds: GridRect) -> None:
        self._bounds = bounds
        if not visible:
            self.hide()
            return
        dpr = max(1.0, self.devicePixelRatioF() or 1.0)
        self.setGeometry(
            round(bounds.left / dpr),
            round(bounds.top / dpr),
            max(40, round(bounds.width / dpr)),
            max(40, round(bounds.height / dpr)),
        )
        self.show()
        self.raise_()
        self.update()

    def paintEvent(self, _ev: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = float(self.width())
        h = float(self.height())

        p.fillRect(QRectF(0, 0, w, h), QColor(0, 0, 0, 96))

        border_pen = QPen(QColor(255, 255, 255, 230), 2.0)
        line_pen = QPen(QColor(255, 255, 255, 115), 1.0)
        dot_brush = QColor(255, 255, 255, 230)

        p.setPen(border_pen)
        p.drawRect(QRectF(1, 1, w - 2, h - 2))

        cw = w / COLS
        ch = h / ROWS
        font_px = max(10, min(22, int(min(cw, ch) * 0.28)))
        font = QFont("Consolas", font_px, QFont.Weight.Bold)
        p.setFont(font)

        num = 1
        for r in range(ROWS):
            for c in range(COLS):
                rx = c * cw
                ry = r * ch
                cell_rect = QRectF(rx, ry, cw, ch)
                p.setPen(line_pen)
                p.drawRect(cell_rect)

                cx = rx + cw / 2.0
                cy = ry + ch / 2.0
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(dot_brush)
                p.drawEllipse(QRectF(cx - 2.5, cy - 2.5, 5.0, 5.0))

                pill_w = min(cw - 4, max(26.0, font_px * 2.0))
                pill_h = min(ch - 4, max(18.0, font_px * 1.35))
                pill = QRectF(cx - pill_w / 2.0, cy - pill_h - 4.0, pill_w, pill_h)
                if pill.top() < ry + 2:
                    pill.moveCenter(cell_rect.center())
                p.setBrush(QColor(0, 0, 0, 235))
                p.setPen(QPen(QColor(255, 255, 255, 210), 1.0))
                p.drawRoundedRect(pill, 4.0, 4.0)

                p.setPen(QColor("#ffffff"))
                p.drawText(pill, Qt.AlignmentFlag.AlignCenter, str(num))
                num += 1
