"""Small building blocks shared by the pages."""

from collections.abc import Callable
from functools import cache

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionButton,
    QStylePainter,
    QVBoxLayout,
    QWidget,
)

from taskhub.core.models import Priority
from taskhub.ui import motion
from taskhub.ui.icons import icon, pixmap
from taskhub.ui.motion import Glide
from taskhub.ui.theme import (
    CREAM,
    DISPLAY_FONT,
    HOVER,
    INK,
    LINE,
    NAVY,
    PRIORITY_COLORS,
    YELLOW,
    mix,
    tint,
)


class FadingButton(QPushButton):
    """A button that fades into its hover style instead of jumping to it."""

    def __init__(self, text: str = "", name: str = "") -> None:
        super().__init__(text, objectName=name)
        self._hover = Glide(self, motion.HOVER_MS)

    def enterEvent(self, event) -> None:
        self._hover.to(1)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover.to(0)
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        option = QStyleOptionButton()
        self.initStyleOption(option)
        painter = QStylePainter(self)
        amount = self._hover.value if self.isEnabled() and not self.isDown() else 0
        if not self.isDown():
            option.state &= ~QStyle.StateFlag.State_MouseOver
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        if amount:
            option.state |= QStyle.StateFlag.State_MouseOver
            painter.setOpacity(amount)
            painter.drawControl(QStyle.ControlElement.CE_PushButton, option)


class ClickableFrame(QFrame):
    """A frame that acts like a button: click it, or press Enter or Space."""

    activated = Signal()

    def __init__(self, name: str) -> None:
        super().__init__(objectName=name)
        self._hover = Glide(self, motion.HOVER_MS)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def enterEvent(self, event) -> None:
        self._hover.to(1)

    def leaveEvent(self, event) -> None:
        self._hover.to(0)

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

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._hover.value:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setOpacity(self._hover.value * 0.6)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(HOVER))
            # Leaves the coloured edge and the focus frame visible.
            painter.drawRoundedRect(self.rect().adjusted(3, 1, -1, -1), 5, 5)


class Lifting:
    """Gives a frame a tinted surface that rises a little under the mouse.

    Use it as the first base class, and call `set_surface` once the layout exists. The
    surface moves inside the frame, so the frame itself never moves away from the mouse.
    """

    _LIFT = 2
    _SHADOW = 5  # room below the surface

    def set_surface(
        self,
        accent: str,
        fill: str,
        padding: tuple[int, int, int, int],
        radius: int = 10,
        strength: float = 0.13,
        is_flat: bool = False,
    ) -> None:
        """Set the colours, and the space (left, top, right, bottom) around the content.

        `strength` is how much of the accent is mixed in. A flat surface looks finished
        with: it has no shadow or light until the mouse reaches it.
        """
        self._accent = accent
        self._strength = strength
        self._is_flat = is_flat
        self._fill = fill
        self._padding = padding
        self._radius = radius
        self._raised_by = 0
        self._lift = Glide(self, motion.HOVER_MS, on_step=self._show_lift)
        self._place_content()

    def surface(self) -> QRect:
        """The part of the frame that looks like the card."""
        return self.rect().adjusted(
            0, self._LIFT - self._raised_by, 0, -self._SHADOW - self._raised_by
        )

    def is_active(self) -> bool:
        return self.underMouse() or self.hasFocus()

    def update_lift(self) -> None:
        self._lift.to(1 if self.is_active() else 0)

    def enterEvent(self, event) -> None:
        self._lift.to(1)

    def leaveEvent(self, event) -> None:
        self._lift.to(1 if self.hasFocus() else 0)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self.update_lift()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.update_lift()

    def paintEvent(self, event) -> None:
        amount = self._lift.value
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.surface()).adjusted(0.5, 0.5, -0.5, -0.5)
        depth = amount if self._is_flat else 0.55 + 0.45 * amount
        if depth:
            painter.setOpacity(depth)
            self._draw_shadow(painter)
            painter.setOpacity(1)

        fill = mix(self._fill, HOVER, 0.35 * amount).name()
        gradient = QLinearGradient(area.topLeft(), QPointF(area.center().x(), area.bottom()))
        gradient.setColorAt(0, mix(fill, self._accent, self._strength))
        gradient.setColorAt(1, QColor(fill))
        marked = self.hasFocus() or self.property("selected")
        painter.setPen(QColor(YELLOW) if marked else mix(LINE, self._accent, 0.6 * amount))
        painter.setBrush(gradient)
        painter.drawRoundedRect(area, self._radius, self._radius)
        if not (self._is_flat or marked):
            painter.setPen(mix(fill, CREAM, 0.18))
            painter.drawLine(
                QPointF(area.left() + self._radius, area.top()),
                QPointF(area.right() - self._radius, area.top()),
            )

    def _draw_shadow(self, painter: QPainter) -> None:
        """Draw the ready-made shadow: its two ends, and its middle stretched between them."""
        ratio = self.devicePixelRatioF()
        image = _shadow(self._radius, self._SHADOW, ratio)
        end = self._radius + self._SHADOW
        height = image.height() / ratio
        surface = self.surface()
        top = surface.bottom() + 1 + self._SHADOW - height
        left, width = surface.left(), surface.width()
        for x, part, source, source_width in (
            (left, end, 0, end),
            (left + end, width - 2 * end, end, 2),
            (left + width - end, end, end + 2, end),
        ):
            painter.drawPixmap(
                QRectF(x, top, part, height),
                image,
                QRectF(source * ratio, 0, source_width * ratio, image.height()),
            )

    def _show_lift(self) -> None:
        raised_by = round(self._LIFT * self._lift.value)
        if raised_by != self._raised_by:
            self._raised_by = raised_by
            self._place_content()
        self.update()

    def _place_content(self) -> None:
        left, top, right, bottom = self._padding
        self.layout().setContentsMargins(
            left,
            top + self._LIFT - self._raised_by,
            right,
            bottom + self._SHADOW + self._raised_by,
        )


@cache
def _shadow(radius: int, reach: int, ratio: float) -> QPixmap:
    """Return the bottom part of a soft shadow. Drawing it once keeps every card cheap."""
    width, height = 2 * (radius + reach) + 2, radius + reach
    image = QPixmap(round(width * ratio), round(height * ratio))
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(0, 0, 0, 32))
    for step in range(1, reach + 1):
        painter.drawRoundedRect(
            QRectF(step - 1, -height, width - 2 * (step - 1), height + radius + step),
            radius,
            radius,
        )
    painter.end()
    return image


class CountingLabel(QLabel):
    """A number that counts to each new value. `text` is always the real value."""

    def __init__(self, name: str, on_step: Callable[[], None] = lambda: None) -> None:
        super().__init__("0", objectName=name)
        self._shown = Glide(self, motion.PROGRESS_MS, on_step=lambda: (self.update(), on_step()))

    def shown(self) -> float:
        """What is visible at this moment, which may still be on its way."""
        return self._shown.value

    def show_number(self, number: int) -> None:
        self.setText(str(number))
        self._shown.to(number)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(self.rect(), self.alignment(), str(round(self._shown.value)))


class ProgressRing(QWidget):
    """A percentage as a ring that moves smoothly to a new value.

    A dimmer part after it shows what has been started.
    """

    _WIDTH = 9

    def __init__(self) -> None:
        super().__init__()
        self._value = 0
        self._shown = Glide(self, motion.PROGRESS_MS)
        self._started = Glide(self, motion.PROGRESS_MS)
        self.setFixedSize(96, 96)
        self.setAccessibleName("0% completed")

    def value(self) -> int:
        return self._value

    def set_value(self, percent: int, started: int = 0) -> None:
        self._value = percent
        self.setAccessibleName(f"{percent}% completed")
        self._shown.to(percent)
        self._started.to(started)

    def paintEvent(self, event) -> None:
        shown = self._shown.value
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        margin = self._WIDTH / 2 + 1
        ring = QRectF(self.rect()).adjusted(margin, margin, -margin, -margin)
        painter.setPen(QPen(QColor(NAVY), self._WIDTH))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(ring)
        for color, percent in (
            (mix(NAVY, YELLOW, 0.4), shown + self._started.value if self._started.value else 0),
            (QColor(YELLOW), shown),
        ):
            if percent > 0:
                pen = QPen(color, self._WIDTH)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                # Angles are in sixteenths of a degree; negative is clockwise.
                painter.drawArc(ring, 90 * 16, round(-percent * 3.6 * 16))
        painter.setPen(QColor(CREAM))
        painter.setFont(QFont(DISPLAY_FONT, 17, QFont.Weight.DemiBold))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, f"{round(shown)}%")


class Meter(QWidget):
    """A percentage as a thin bar that grows from `start`."""

    def __init__(self, percent: int, color: str, start: float = 0) -> None:
        super().__init__()
        self._color = color
        self._shown = Glide(self, motion.PROGRESS_MS, start)
        self._shown.to(percent)
        self.setFixedHeight(8)
        self.setMinimumWidth(60)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def shown(self) -> float:
        """What the bar shows at this moment, which may still be on its way."""
        return self._shown.value

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        bar = QRectF(self.rect())
        painter.setBrush(QColor(NAVY))
        painter.drawRoundedRect(bar, 4, 4)
        if self._shown.value > 0:
            bar.setWidth(max(bar.width() * self._shown.value / 100, bar.height()))
            gradient = QLinearGradient(bar.topLeft(), bar.topRight())
            gradient.setColorAt(0, mix(NAVY, self._color, 0.6))
            gradient.setColorAt(1, QColor(self._color))
            painter.setBrush(gradient)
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


def chip_width(text: str, font: QFont) -> int:
    return QFontMetrics(_chip_font(font)).horizontalAdvance(text) + 16


def paint_chip(painter: QPainter, area: QRect, text: str, color: str) -> None:
    """Draw a coloured label like `tag`, for places that have no room for widgets."""
    painter.setFont(_chip_font(painter.font()))
    metrics = painter.fontMetrics()
    width = min(metrics.horizontalAdvance(text) + 16, area.width())
    chip = QRect(area.left(), area.center().y() - 10, width, 21)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    background = QColor(color)
    background.setAlphaF(0.14)
    painter.setBrush(background)
    painter.drawRoundedRect(chip, 8, 8)
    painter.setPen(QColor(color))
    text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, width - 12)
    painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, text)


def _chip_font(base: QFont) -> QFont:
    font = QFont(base)
    font.setPointSizeF(8.5)
    font.setWeight(QFont.Weight.Bold)
    return font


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


class PriorityTag(ElidedLabel):
    """A priority as a word with one, two or three bars, so colour is not the only sign."""

    _BARS = 12  # their width, with the space after them

    def __init__(self, priority: Priority) -> None:
        super().__init__(priority.value, "tag", padding=8)
        self._color = PRIORITY_COLORS[priority]
        self._level = {Priority.LOW: 1, Priority.MEDIUM: 2, Priority.HIGH: 3}[priority]
        policy = QSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        policy.setRetainSizeWhenHidden(True)
        self.setSizePolicy(policy)
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setStyleSheet(
            f"background: {tint(self._color)}; color: {self._color}; "
            f"padding-left: {8 + self._BARS}px;"
        )

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        bottom = self.height() // 2 + 5
        for index in range(3):
            painter.setOpacity(1 if index < self._level else 0.3)
            height = 4 + index * 3
            painter.fillRect(8 + index * 4, bottom - height, 3, height, QColor(self._color))


def button(text: str, icon_name: str, name: str = "") -> FadingButton:
    """Create a button with an icon. Name it "primary" for the main action."""
    # The space separates the text from the icon; Qt has no setting for that.
    result = FadingButton(f" {text}" if text else "", name)
    result.setAccessibleName(text)
    result.setIcon(icon(icon_name, INK if name == "primary" else CREAM))
    return result


def set_state(widget: QWidget, name: str, value: object) -> None:
    """Change a property that the stylesheet depends on, and restyle the widget."""
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
