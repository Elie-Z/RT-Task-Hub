"""Short animations. Nothing here runs while the application is idle.

Whatever is animated already has its new state: motion only shows what has changed.
With "Show animations in Windows" turned off, everything appears at once.
"""

from collections.abc import Callable

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QEvent,
    QPoint,
    QRect,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QWidget

HOVER_MS = 160
MOVE_MS = 260
PAGE_MS = 180
PROGRESS_MS = 600

_PAGE_RISE = 10  # how far a new page moves up, in pixels


def is_wanted() -> bool:
    hints = QGuiApplication.styleHints()
    accessibility = hints.accessibility()  # belongs to `hints`, which must stay alive
    return accessibility.motionPreference() != Qt.MotionPreference.ReducedMotion


class Glide(QVariantAnimation):
    """A number that moves smoothly to each new target, repainting its widget.

    While the widget is hidden the number waits, so that the change can be seen when
    the widget is shown again.
    """

    def __init__(
        self,
        widget: QWidget,
        duration: int,
        start: float = 0.0,
        on_step: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(widget)
        self.value = float(start)
        self.target = float(start)
        self._from = self.value
        self._widget = widget
        self._on_step = on_step or widget.update
        self.setStartValue(0.0)
        self.setEndValue(1.0)
        self.setDuration(duration)
        self.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.valueChanged.connect(self._step)
        widget.installEventFilter(self)

    def to(self, target: float) -> None:
        if target == self.target:
            return
        self.target = float(target)
        self.stop()
        if not is_wanted():
            self._finish()
        elif self._widget.isVisible():
            self._run()

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.Show and self.value != self.target:
            if is_wanted():
                QTimer.singleShot(PAGE_MS, self, self._run)  # after the page has appeared
            else:
                self._finish()
        return False

    def _run(self) -> None:
        self.stop()
        self._from = self.value
        self.start()

    def _step(self, progress: float) -> None:
        if self.state() != QAbstractAnimation.State.Running:
            return
        self.value = self._from + (self.target - self._from) * progress
        self._on_step()

    def _finish(self) -> None:
        self.value = self.target
        self._on_step()


class Overlay(QWidget):
    """Draws something for a moment on top of its parent, then deletes itself."""

    def __init__(
        self,
        parent: QWidget,
        area: QRect,
        duration: int,
        draw: Callable[[QPainter, QRect, float], None],
    ) -> None:
        super().__init__(parent)
        self._draw = draw
        self._progress = 0.0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(area)
        animation = QVariantAnimation(self)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setDuration(duration)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.valueChanged.connect(self._step)
        animation.finished.connect(self._end)
        self.show()
        self.raise_()
        animation.start()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._draw(painter, self.rect(), self._progress)

    def _step(self, progress: float) -> None:
        self._progress = progress
        self.update()

    def _end(self) -> None:
        self.hide()
        self.deleteLater()


def snapshot(widget: QWidget, background: str | None = None) -> QPixmap:
    """Return a picture of a widget, see-through where it draws nothing."""
    ratio = widget.devicePixelRatioF()
    image = QPixmap(widget.size() * ratio)
    image.setDevicePixelRatio(ratio)
    image.fill(QColor(background) if background else Qt.GlobalColor.transparent)
    widget.render(image, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
    return image


def change_page(pages: QWidget, change: Callable[[], None], background: str) -> None:
    """Carry out `change`, and let the new page rise into place over the old one."""
    if not (pages.isVisible() and is_wanted()):
        change()
        return
    before = snapshot(pages, background)
    change()
    after = snapshot(pages, background)

    def draw(painter: QPainter, area: QRect, progress: float) -> None:
        # The old page is gone before the new one is readable, so their texts do not mix.
        painter.fillRect(area, QColor(background))
        painter.setOpacity(max(0, 1 - progress * 3))
        painter.drawPixmap(0, 0, before)
        painter.setOpacity(progress)
        painter.drawPixmap(0, round(_PAGE_RISE * (1 - progress)), after)

    overlay = Overlay(pages, pages.rect(), PAGE_MS, draw)
    # Lets Qt skip the page below, which is what makes this cheap.
    overlay.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)


def pulse(parent: QWidget, area: QRect, color: str, radius: int = 10) -> None:
    """Send a fading ring out from an area, to confirm that something happened."""
    if not is_wanted():
        return
    reach = 8

    def draw(painter: QPainter, rect: QRect, progress: float) -> None:
        ring = QColor(color)
        ring.setAlphaF(0.65 * (1 - progress))
        pen = painter.pen()
        pen.setColor(ring)
        pen.setWidthF(3)
        painter.setPen(pen)
        inset = 2 + round((reach - 2) * (1 - progress))
        corner = radius + reach - inset
        painter.drawRoundedRect(rect.adjusted(inset, inset, -inset, -inset), corner, corner)

    Overlay(parent, area.adjusted(-reach, -reach, reach, reach), 420, draw)


def fade_out(parent: QWidget, position: QPoint, image: QPixmap) -> None:
    """Let a picture of something that has just gone slide away."""
    if not is_wanted():
        return
    size = image.deviceIndependentSize().toSize()

    def draw(painter: QPainter, area: QRect, progress: float) -> None:
        painter.setOpacity(1 - progress**2)
        painter.drawPixmap(round(16 * progress**2), 0, image)

    Overlay(parent, QRect(position, size), 420, draw)
