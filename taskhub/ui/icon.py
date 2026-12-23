"""The application's icon, drawn in code so there is no image file to package."""

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap


def create_icon() -> QIcon:
    return QIcon(draw_icon(64))


def draw_icon(size: int) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 64, size / 64)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#0F766E"))
    painter.drawRoundedRect(4, 4, 56, 56, 14, 14)
    check_mark = QPen(QColor("#FFFFFF"), 7)
    check_mark.setCapStyle(Qt.PenCapStyle.RoundCap)
    check_mark.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(check_mark)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPolyline([QPointF(19, 33), QPointF(28, 42), QPointF(45, 23)])
    painter.end()
    return pixmap
