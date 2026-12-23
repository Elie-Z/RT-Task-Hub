"""Small building blocks shared by the pages."""

from PySide6.QtCore import QEasingCurve, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from taskhub.ui.icons import icon, pixmap
from taskhub.ui.theme import CREAM, DISPLAY_FONT, INK, NAVY, YELLOW, tint


class ClickableFrame(QFrame):
    """A frame that acts like a button: click it, or press Enter or Space."""

    activated = Signal()

    def __init__(self, name: str) -> None:
        super().__init__(objectName=name)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event) -> None:
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        released_inside = self.rect().contains(event.position().toPoint())
        if event.button() == Qt.MouseButton.LeftButton and released_inside:
            self.activated.emit()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.activated.emit()
        else:
            super().keyPressEvent(event)


class ProgressRing(QWidget):
    """A percentage as a ring that moves smoothly to a new value."""

    _WIDTH = 9

    def __init__(self) -> None:
        super().__init__()
        self._value = 0
        self._shown = 0.0
        self.setFixedSize(96, 96)
        self.setAccessibleName("0% completed")
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(500)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._show_step)

    def value(self) -> int:
        return self._value

    def set_value(self, percent: int) -> None:
        if percent == self._value:
            return
        self._value = percent
        self.setAccessibleName(f"{percent}% completed")
        self._animation.stop()
        self._animation.setStartValue(self._shown)
        self._animation.setEndValue(float(percent))
        self._animation.start()

    def _show_step(self, value: float) -> None:
        self._shown = value
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        margin = self._WIDTH / 2 + 1
        ring = QRectF(self.rect()).adjusted(margin, margin, -margin, -margin)
        painter.setPen(QPen(QColor(NAVY), self._WIDTH))
        painter.drawEllipse(ring)
        if self._shown > 0:
            pen = QPen(QColor(YELLOW), self._WIDTH)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            # Angles are in sixteenths of a degree; negative is clockwise.
            painter.drawArc(ring, 90 * 16, round(-self._shown * 3.6 * 16))
        painter.setPen(QColor(CREAM))
        painter.setFont(QFont(DISPLAY_FONT, 17, QFont.Weight.DemiBold))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, f"{round(self._shown)}%")


class Meter(QWidget):
    """A percentage as a thin bar."""

    def __init__(self, percent: int, color: str) -> None:
        super().__init__()
        self._percent = percent
        self._color = color
        self.setFixedHeight(8)
        self.setMinimumWidth(60)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        bar = QRectF(self.rect())
        painter.setBrush(QColor(NAVY))
        painter.drawRoundedRect(bar, 4, 4)
        if self._percent:
            bar.setWidth(max(bar.width() * self._percent / 100, bar.height()))
            painter.setBrush(QColor(self._color))
            painter.drawRoundedRect(bar, 4, 4)


def plain_label(text: str, name: str, wrap: bool = False) -> QLabel:
    """Create a label for text the user typed, which must not be read as HTML."""
    label = QLabel(text, objectName=name)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(wrap)
    return label


class ElidedLabel(QLabel):
    """One line of plain text, shortened with "…" when there is not enough room."""

    def __init__(self, text: str, name: str, padding: int = 0) -> None:
        super().__init__(text, objectName=name)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setToolTip(text)
        self._padding = padding

    def minimumSizeHint(self) -> QSize:
        return QSize(40, super().minimumSizeHint().height())

    def paintEvent(self, event) -> None:
        # The stylesheet's background has already been painted at this point.
        painter = QPainter(self)
        area = self.rect().adjusted(self._padding, 0, -self._padding, 0)
        text = self.fontMetrics().elidedText(
            self.text(), Qt.TextElideMode.ElideRight, area.width()
        )
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(area, self.alignment(), text)


def panel(spacing: int = 10) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame(objectName="panel")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(18, 16, 18, 16)
    layout.setSpacing(spacing)
    return frame, layout


def icon_chip(name: str, color: str, size: int = 34) -> QLabel:
    """Create an icon on a tinted square of the same colour."""
    chip = QLabel()
    chip.setPixmap(pixmap(name, color, size // 2 + 1))
    chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
    chip.setFixedSize(size, size)
    chip.setStyleSheet(f"background: {tint(color)}; border-radius: {size // 4 + 1}px;")
    return chip


def picture(image: QPixmap) -> QLabel:
    label = QLabel()
    label.setPixmap(image)
    return label


def tag(text: str, color: str) -> QLabel:
    """Create a coloured label, such as a task's category or priority."""
    label = ElidedLabel(text, "tag", padding=8)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    label.setStyleSheet(f"background: {tint(color)}; color: {color};")
    return label


def button(text: str, icon_name: str, name: str = "") -> QPushButton:
    """Create a button with an icon. Name it "primary" for the main action."""
    # The space separates the text from the icon; Qt has no setting for that.
    result = QPushButton(f" {text}" if text else "", objectName=name)
    result.setAccessibleName(text)
    result.setIcon(icon(icon_name, INK if name == "primary" else CREAM))
    return result


def set_state(widget: QWidget, name: str, value: object) -> None:
    """Change a property that the stylesheet depends on, and restyle the widget."""
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
