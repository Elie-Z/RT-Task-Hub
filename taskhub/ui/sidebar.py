"""The sidebar: the product's name, the pages and the lists that tasks draw on."""

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from taskhub import APP_NAME, __version__
from taskhub.config import logo_path
from taskhub.ui.icon import draw_icon
from taskhub.ui.icons import icon
from taskhub.ui.theme import INK, MUTED
from taskhub.ui.widgets import picture, set_state

_WIDTH = 216
_COMPACT_WIDTH = 72
_MARK_SIZE = 40
_LOGO_SIZE = QSize(150, 24)  # the most space a company logo can take up

_PAGES = (("Dashboard", "grid"), ("Board", "columns"), ("Team", "users"), ("Escalations", "flag"))


class Sidebar(QFrame):
    page_selected = Signal(int)
    categories_requested = Signal()
    calendars_requested = Signal()

    def __init__(self) -> None:
        super().__init__(objectName="sidebar")
        self.setFixedWidth(_WIDTH)
        self._compact = False

        self.page_buttons = QButtonGroup(self)
        self._buttons: list[_NavButton] = []
        for index, (name, icon_name) in enumerate(_PAGES):
            button = _NavButton(name, icon_name)
            button.setCheckable(True)
            self.page_buttons.addButton(button, index)
            self._buttons.append(button)
        self.page_buttons.button(0).setChecked(True)
        self.page_buttons.idClicked.connect(self.page_selected)

        categories_button = _NavButton("Categories", "tag")
        categories_button.clicked.connect(self.categories_requested)
        calendars_button = _NavButton("Calendars", "calendar")
        calendars_button.clicked.connect(self.calendars_requested)
        self._buttons += [categories_button, calendars_button]

        self._product_name = _create_product_name()
        self._logo = _create_logo(self.devicePixelRatioF())
        # Whatever only fits when the sidebar has its full width.
        self._wide_only = [
            self._product_name,
            QLabel("WORKSPACE", objectName="navSection"),
            QLabel("MANAGE", objectName="navSection"),
            QLabel(f"Version {__version__}", objectName="version"),
        ]
        _, workspace, manage, version = self._wide_only

        brand = QHBoxLayout()
        brand.setContentsMargins(4, 0, 0, 0)
        brand.setSpacing(11)
        ratio = self.devicePixelRatioF()
        mark = draw_icon(round(_MARK_SIZE * ratio))
        mark.setDevicePixelRatio(ratio)
        brand.addWidget(picture(mark))
        brand.addWidget(self._product_name, stretch=1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 20, 12, 16)
        layout.setSpacing(4)
        layout.addLayout(brand)
        layout.addSpacing(22)
        for label in (workspace, manage):
            label.setContentsMargins(12, 0, 0, 4)
        layout.addWidget(workspace)
        for button in self._buttons[: len(_PAGES)]:
            layout.addWidget(button)
        layout.addSpacing(18)
        layout.addWidget(manage)
        layout.addWidget(categories_button)
        layout.addWidget(calendars_button)
        layout.addStretch()
        if self._logo:
            self._logo.setContentsMargins(12, 0, 0, 8)
            self._wide_only.append(self._logo)
            layout.addWidget(self._logo)
        version.setContentsMargins(12, 0, 0, 0)
        layout.addWidget(version)

    def show_open_work(self, team: int, escalations: int) -> None:
        self._buttons[2].show_count(team)
        self._buttons[3].show_count(escalations)

    def set_compact(self, compact: bool) -> None:
        """Show only icons, to leave more room for the page."""
        if compact == self._compact:
            return
        self._compact = compact
        self.setFixedWidth(_COMPACT_WIDTH if compact else _WIDTH)
        for widget in self._wide_only:
            widget.setVisible(not compact)
        for button in self._buttons:
            button.set_compact(compact)


class _NavButton(QPushButton):
    """A sidebar entry, optionally with the number of items that need attention."""

    def __init__(self, name: str, icon_name: str) -> None:
        super().__init__(objectName="navButton")
        self._name = name
        self._count = 0
        self._compact = False
        self.setAccessibleName(name)
        self.setIcon(icon(icon_name, MUTED, checked_color=INK))
        self.setIconSize(QSize(20, 20))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

        self._badge = QLabel(objectName="navBadge")
        self._badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 10, 0)
        layout.addStretch()
        layout.addWidget(self._badge)
        self._badge.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._update()
        self.toggled.connect(lambda checked: set_state(self._badge, "current", checked))

    def show_count(self, count: int) -> None:
        self._count = count
        self._badge.setText(str(count))
        self.setAccessibleName(f"{self._name}, {count} open" if count else self._name)
        self._update()

    def set_compact(self, compact: bool) -> None:
        self._compact = compact
        self._update()

    def _update(self) -> None:
        self.setText("" if self._compact else f"  {self._name}")
        self.setToolTip(self.accessibleName() if self._compact else "")
        self._badge.setVisible(self._count > 0 and not self._compact)


def _create_product_name() -> QWidget:
    # "RTEM Task Hub" as a large first word with the rest below it.
    first, rest = APP_NAME.split(" ", 1)
    name = QWidget()
    name.setAccessibleName(APP_NAME)
    layout = QVBoxLayout(name)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    layout.addWidget(QLabel(first, objectName="productName"))
    layout.addWidget(QLabel(rest.upper(), objectName="productLine"))
    return name


def _create_logo(ratio: float) -> QLabel | None:
    logo = QPixmap(str(logo_path()))  # empty if the file is missing or unreadable
    if logo.isNull():
        return None
    # Drawn at the screen's full resolution, so it stays sharp when scaled.
    logo = logo.scaled(
        _LOGO_SIZE * ratio,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    logo.setDevicePixelRatio(ratio)
    label = picture(logo)
    label.setObjectName("logo")
    return label
