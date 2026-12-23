"""The application's icon: a check mark inside an orbit. Drawn in code, at any size."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

from taskhub.ui.theme import CREAM, NAVY, YELLOW


def create_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128):
        icon.addPixmap(draw_icon(size))
    return icon


def draw_icon(size: int) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 64, size / 64)
    small = size < 32  # fewer, thicker details, so it is still readable

    painter.setPen(QPen(QColor("#2B4557"), 1.5))
    painter.setBrush(QColor(NAVY))
    painter.drawRoundedRect(QRectF(1, 1, 62, 62), 15, 15)

    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(_round_pen(YELLOW, 7 if small else 4.5))
    ring = QRectF(11, 11, 42, 42)
    if small:
        painter.drawEllipse(ring)
    else:
        # The orbit is open at the top right, where the satellite is.
        painter.drawArc(ring, 72 * 16, 306 * 16)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(YELLOW))
        painter.drawEllipse(QPointF(46.8, 17.2), 4.6, 4.6)
        painter.setBrush(Qt.BrushStyle.NoBrush)

    painter.setPen(_round_pen(CREAM, 7 if small else 5.5))
    painter.drawPolyline([QPointF(23.5, 33), QPointF(30, 39.5), QPointF(41, 26.5)])
    painter.end()
    return pixmap


def _round_pen(color: str, width: float) -> QPen:
    pen = QPen(QColor(color), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen
