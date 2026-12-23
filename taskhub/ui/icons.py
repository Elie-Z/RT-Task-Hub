"""The icon set: line icons from the `assets` folder, in any colour and size."""

from functools import cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

from taskhub.ui.theme import CREAM

_ASSETS = Path(__file__).parent / "assets"
_DISABLED = "#73899A"


def pixmap(name: str, color: str = CREAM, size: int = 18) -> QPixmap:
    # Drawn at the screen's full resolution, so it is sharp when Windows is scaled.
    return _draw(name, color, size, QApplication.instance().devicePixelRatio())


def icon(name: str, color: str = CREAM, checked_color: str | None = None) -> QIcon:
    result = QIcon(pixmap(name, color))
    result.addPixmap(pixmap(name, _DISABLED), QIcon.Mode.Disabled)
    if checked_color:
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Active):
            result.addPixmap(pixmap(name, checked_color), mode, QIcon.State.On)
    return result


def dot(color: str, size: int = 10) -> QPixmap:
    ratio = QApplication.instance().devicePixelRatio()
    image = QPixmap(round(size * ratio), round(size * ratio))
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(QRectF(image.rect()))
    painter.end()
    image.setDevicePixelRatio(ratio)
    return image


@cache
def _draw(name: str, color: str, size: int, ratio: float) -> QPixmap:
    # The files are cream, so that the stylesheet can use them directly.
    svg = (_ASSETS / f"{name}.svg").read_text("utf-8").replace(CREAM, color)
    image = QPixmap(round(size * ratio), round(size * ratio))
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(image.rect()))
    painter.end()
    image.setDevicePixelRatio(ratio)
    return image
