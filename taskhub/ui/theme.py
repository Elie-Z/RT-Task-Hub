"""The visual design: colours, typography and the shared stylesheet.

The look is "mission control". Surfaces are layers of navy that get lighter the
closer they are to the user. Light comes from above: what is raised has a lighter top
edge, and what holds other things, such as a column, is recessed. Text is cream. Yellow is kept for what is active: the
current page, today, work in progress and the main action. The other colours always
carry a meaning, such as a status, and are never decoration.
"""

from pathlib import Path
from string import Template

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

from taskhub.core.models import Priority, Status

# Surfaces, from the back to the front
NIGHT = "#0A1620"
WELL = "#0B1822"  # recessed: columns, days and tables
GROUND = "#0D1B27"  # behind the panels
NAVY = "#0E1E2A"
SURFACE = "#152938"
RAISED = "#1E3647"
HOVER = "#294558"
LINE = "#2B4557"
ROW_LINE = "#1A2F3E"

# Text
CREAM = "#F3EEE8"
MUTED = "#A9B9C6"
INK = NAVY  # on yellow

# Accents
YELLOW = "#FED140"
MINT = "#6FD6A8"  # done, approved
CORAL = "#FF8F80"  # overdue, high priority, declined
APRICOT = "#FFB870"  # needs attention, medium priority
SKY = "#83C5F2"  # neutral information, low priority
VIOLET = "#BBA8FF"  # from outside calendars

STATUS_COLORS = {Status.TO_DO: SKY, Status.IN_PROGRESS: YELLOW, Status.COMPLETED: MINT}
PRIORITY_COLORS = {Priority.HIGH: CORAL, Priority.MEDIUM: APRICOT, Priority.LOW: SKY}

# Told apart by hue and always shown with the category's name.
_CATEGORY_COLORS = (
    "#83C5F2", "#6FD6A8", "#BBA8FF", "#FF9FB2", "#F2D27A", "#A9B9C6", "#7FD8D8", "#E8A9E0"
)

DISPLAY_FONT = "Bahnschrift"  # part of Windows 10 and 11


def category_colors(categories: list[str]) -> dict[str, str]:
    """Give each category a colour. New ones are added last, so colours stay put."""
    return {
        name: _CATEGORY_COLORS[index % len(_CATEGORY_COLORS)]
        for index, name in enumerate(categories)
    }


def tint(color: str, opacity: float = 0.14) -> str:
    """Return a see-through version of a colour, for the background of a label."""
    parsed = QColor(color)
    return f"rgba({parsed.red()}, {parsed.green()}, {parsed.blue()}, {round(opacity * 255)})"


def mix(first: str, second: str, amount: float) -> QColor:
    """Return the colour that is `amount` (0 to 1) of the way from the first to the second."""
    a, b = QColor(first), QColor(second)
    return QColor.fromRgbF(
        a.redF() + (b.redF() - a.redF()) * amount,
        a.greenF() + (b.greenF() - a.greenF()) * amount,
        a.blueF() + (b.blueF() - a.blueF()) * amount,
    )


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark)  # also makes title bars dark
    app.setFont(QFont("Segoe UI", 10))

    # For the parts that Qt draws without the stylesheet, such as the pop-up calendar.
    palette = QPalette()
    role = QPalette.ColorRole
    for roles, color in (
        ((role.Window, role.AlternateBase), SURFACE),
        ((role.Base,), NAVY),
        ((role.Button, role.ToolTipBase), RAISED),
        ((role.WindowText, role.Text, role.ButtonText, role.ToolTipText, role.BrightText), CREAM),
        ((role.PlaceholderText,), "#8A9DAC"),
        ((role.Highlight, role.Accent), YELLOW),
        ((role.HighlightedText,), INK),
        ((role.Link,), SKY),
    ):
        for each in roles:
            palette.setColor(each, QColor(color))
    for each in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, each, QColor("#73899A"))
    app.setPalette(palette)
    app.setStyleSheet(_stylesheet())


def _stylesheet() -> str:
    names = {
        name.lower(): value
        for name, value in globals().items()
        if name.isupper() and isinstance(value, str)
    }
    return _TEMPLATE.substitute(
        names,
        assets=(Path(__file__).parent / "assets").as_posix(),
        coral_tint=tint(CORAL),
    )


_TEMPLATE = Template("""
QMainWindow { background: $ground; }
QDialog { background: $surface; }
QLabel { background: transparent; }
QToolTip { background: $raised; color: $cream; border: 1px solid $line; padding: 5px 8px; }

/* Typography */
#pageTitle { font-family: $display_font; font-size: 21pt; font-weight: 600; }
#dialogTitle { font-family: $display_font; font-size: 16pt; font-weight: 600; }
#sectionTitle { font-family: $display_font; font-size: 12pt; font-weight: 600; }
#columnTitle { font-family: $display_font; font-size: 11pt; font-weight: 600; }
#groupFigure { font-family: $display_font; font-size: 19pt; font-weight: 600; }
#groupFigure[alert="true"] { color: $coral; }
#secondary, #fieldLabel { color: $muted; }
#fieldLabel { font-size: 9pt; font-weight: 600; }

/* Sidebar */
#sidebar { background: $night; border-right: 1px solid #1A2C3A; }
#productName { font-family: $display_font; font-size: 17pt; font-weight: 700; }
#productLine { color: $yellow; font-size: 8pt; font-weight: 600; }
#navSection, #version { color: #8A9DAC; font-size: 8pt; font-weight: 600; }
#navButton {
    background: transparent; border: 2px solid transparent; border-radius: 9px;
    color: $muted; font-weight: 600; padding: 9px 11px; text-align: left;
}
#navButton:hover { background: $surface; color: $cream; padding: 9px 9px 9px 13px; }
#navButton:checked { background: transparent; color: $ink; padding: 9px 11px; }
#navMarker { background: $yellow; border-radius: 9px; }
#navButton:focus { border-color: $cream; }
#navBadge {
    background: $raised; border-radius: 8px; color: $cream; font-size: 8pt;
    font-weight: 700; padding: 1px 7px;
}
#navBadge[current="true"] { background: $ink; color: $yellow; }

/* Buttons */
QPushButton {
    background: $raised; border: 1px solid $line; border-radius: 8px; color: $cream;
    font-weight: 600; min-height: 18px; padding: 7px 14px;
}
QPushButton:hover { background: $hover; border-color: #3D5B6F; }
QPushButton:pressed { background: $navy; padding: 8px 14px 6px 14px; }
QPushButton:focus { border: 2px solid $sky; padding: 6px 13px; }
QPushButton:disabled { background: transparent; border-color: $line; color: #73899A; }
QPushButton#primary { background: $yellow; border-color: $yellow; color: $ink; }
QPushButton#primary:hover { background: #FFDF73; border-color: #FFDF73; }
QPushButton#primary:pressed { background: #E5B925; }
QPushButton#primary:focus { border: 2px solid $cream; }
QPushButton#primary:disabled { background: $raised; border-color: $raised; color: #8A9DAC; }
QPushButton#danger { background: transparent; border-color: #6B4A4B; color: $coral; }
QPushButton#danger:hover { background: $coral_tint; }
QPushButton#danger:focus { border-color: $coral; }
QPushButton#danger:disabled { border-color: $line; color: #73899A; }
QPushButton#arrow { min-width: 18px; padding: 7px 6px; }
QPushButton#arrow:pressed { padding: 8px 6px 6px 6px; }
QPushButton#arrow:focus { padding: 6px 5px; }
QPushButton#cardAction {
    background: $navy; border-color: #557489; border-radius: 7px; font-size: 9pt;
    min-height: 16px; padding: 3px 9px;
}
QPushButton#cardAction:hover { background: $hover; border-color: $yellow; }
QPushButton#cardAction:focus { border: 1px solid $yellow; }
QPushButton#rowAction {
    background: $navy; border-color: #557489; border-radius: 7px; font-size: 9pt;
    min-height: 16px; padding: 4px 9px;
}
QPushButton#rowAction:hover { background: $hover; border-color: $yellow; }
QPushButton#rowAction:focus { border: 1px solid $yellow; }
QPushButton#tick {
    background: $navy; border-radius: 13px; min-height: 24px; max-height: 24px;
    min-width: 24px; max-width: 24px; padding: 0;
}
QPushButton#tick:hover, QPushButton#tick:focus { border: 1px solid $mint; }

/* Fields */
QLineEdit, QPlainTextEdit, QComboBox, QAbstractSpinBox {
    background: $navy; border: 1px solid #3A5669; border-radius: 8px; color: $cream;
    min-height: 20px; padding: 6px 10px;
    selection-background-color: $yellow; selection-color: $ink;
}
QLineEdit:hover, QPlainTextEdit:hover, QComboBox:hover, QAbstractSpinBox:hover {
    border-color: #557489;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QAbstractSpinBox:focus {
    border: 2px solid $yellow; padding: 5px 9px;
}
QComboBox:disabled, QAbstractSpinBox:disabled { border-color: $line; color: #73899A; }
QComboBox::drop-down, QDateTimeEdit::drop-down {
    subcontrol-origin: padding; subcontrol-position: center right; border: none; width: 28px;
}
QComboBox::down-arrow, QDateTimeEdit::down-arrow {
    image: url("$assets/chevron-down.svg"); height: 14px; width: 14px;
}
QTimeEdit::up-button, QTimeEdit::down-button {
    subcontrol-origin: border; background: transparent; border: none; width: 24px;
}
QTimeEdit::up-button { subcontrol-position: top right; margin-top: 3px; }
QTimeEdit::down-button { subcontrol-position: bottom right; margin-bottom: 3px; }
QTimeEdit::up-arrow { image: url("$assets/chevron-up.svg"); height: 11px; width: 11px; }
QTimeEdit::down-arrow { image: url("$assets/chevron-down.svg"); height: 11px; width: 11px; }
QComboBoxPrivateContainer { background: $raised; border: 1px solid #3A5669; }
QComboBox QAbstractItemView {
    background: $raised; border: none; color: $cream; outline: none; padding: 4px;
}
QMenu {
    background: $raised; border: 1px solid #3A5669; color: $cream; font-size: 10pt; padding: 4px;
}
QComboBox QAbstractItemView::item { min-height: 28px; padding: 0 8px; }
QComboBox QAbstractItemView::item:selected, QMenu::item:selected {
    background: $yellow; border-radius: 5px; color: $ink;
}
QMenu::item { padding: 7px 26px 7px 12px; }
QMenu::separator { background: $line; height: 1px; margin: 4px 8px; }

/* The pop-up calendar of date fields; these names are Qt's own */
#qt_calendar_navigationbar { background: $raised; }
#qt_calendar_navigationbar QToolButton {
    background: transparent; border: none; border-radius: 6px; color: $cream;
    font-weight: 600; margin: 4px 2px; padding: 4px 8px;
}
#qt_calendar_navigationbar QToolButton:hover { background: $hover; }
#qt_calendar_prevmonth { qproperty-icon: url("$assets/chevron-left.svg"); }
#qt_calendar_nextmonth { qproperty-icon: url("$assets/chevron-right.svg"); }
QCalendarWidget QAbstractItemView {
    background: $navy; outline: none; selection-background-color: $yellow; selection-color: $ink;
}

QCheckBox { spacing: 8px; }
QCheckBox::indicator {
    background: $navy; border: 1px solid #557489; border-radius: 5px; height: 17px; width: 17px;
}
QCheckBox::indicator:hover, QCheckBox::indicator:focus { border-color: $yellow; }
QCheckBox::indicator:checked {
    background: $yellow; border-color: $yellow; image: url("$assets/check-dark.svg");
}
QCheckBox::indicator:disabled { background: transparent; border-color: $line; }
QCheckBox:focus { color: $yellow; }

/* Panels and dashboard */
#panel {
    background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1, stop: 0 #1B3243, stop: 1 $surface);
    border: 1px solid #243E4E; border-top-color: #35535F; border-radius: 14px;
}
#row { background: transparent; border: 1px solid transparent; border-radius: 8px; }
#row:focus { border-color: $yellow; }
#rowTitle { font-weight: 600; }
#due { color: $muted; font-size: 9pt; }
#due[overdue="true"] { color: $coral; font-weight: 600; }

/* Week */
#day { background: $well; border: 1px solid #14262F; border-radius: 10px; }
#day[today="true"] { background: #17303F; border-color: $yellow; }
#day[past="true"] #item { background: $surface; }
#day[past="true"] #itemTitle, #day[past="true"] #dayNumber { color: $muted; }
#day[past="true"] #item[kind="overdue"] { background: $raised; }
#day[past="true"] #item[kind="overdue"] #itemTitle { color: $cream; }
#nothing { color: #8A9DAC; font-size: 9pt; }
#dayName { color: $muted; font-size: 9pt; font-weight: 600; }
#dayNumber {
    border-radius: 9px; font-family: $display_font; font-size: 11pt; font-weight: 600;
    padding: 1px 6px;
}
#dayNumber[today="true"] { background: $yellow; color: $ink; }
#addOnDay { background: transparent; border: none; border-radius: 6px; padding: 3px; }
#addOnDay:hover, #addOnDay:focus { background: $hover; }
#item { background: $raised; border: none; border-left: 3px solid $sky; border-radius: 4px; }
#item[kind="event"] { border-left-color: $yellow; }
#item[kind="external"] { border-left-color: $violet; }
#item[kind="pto"] { border-left-color: $mint; }
#item[kind="overdue"] { border-left-color: $coral; }
#item:focus { background: $hover; }
#itemTitle { font-size: 9pt; }
#itemDetail { color: $muted; font-size: 8pt; }
#item[kind="overdue"] #itemDetail { color: $coral; }

/* Reminders */
#reminders { background: $yellow; }
#reminders QLabel { color: $ink; font-weight: 600; }
#reminders QPushButton { background: $ink; border-color: $ink; }

/* Board */
#column {
    background: $well; border: 1px solid #16293A; border-top-color: #081219;
    border-radius: 14px;
}
#column[dropTarget="true"] { background: #132838; }
#column[dropTarget="true"][status="To Do"] { border-color: $sky; }
#column[dropTarget="true"][status="In Progress"] { border-color: $yellow; }
#column[dropTarget="true"][status="Completed"] { border-color: $mint; }
#gap { background: transparent; border: 2px dashed #557489; border-radius: 10px; }
#count {
    background: $raised; border-radius: 9px; color: $cream; font-size: 9pt; font-weight: 700;
    padding: 1px 8px;
}
/* Cards and link categories draw their own surface; see Lifting in widgets.py */
#cardTitle { font-size: 10.5pt; font-weight: 600; }
#cardLine { background: $line; border: none; }
#card[done="true"] #cardTitle { color: $muted; }
#cardDetail { color: $muted; font-size: 9pt; }
#cardDetail[overdue="true"] { color: $coral; font-weight: 600; }
#openWork { color: $yellow; font-size: 9pt; font-weight: 600; }
#tag { border-radius: 8px; font-size: 8pt; font-weight: 700; padding: 2px 8px; }

/* Meetings */
#freeSlot { border: 1px dashed $line; border-radius: 14px; }

/* Important links */
#error { color: $coral; font-weight: 600; }

/* Tables and lists */
QTableWidget, QListWidget {
    background: $well; border: 1px solid #14262F; border-radius: 10px; font-size: 10pt;
    outline: none; selection-background-color: $hover; selection-color: $cream;
}
QListWidget { padding: 4px; }
QListWidget::item { border-radius: 6px; min-height: 24px; padding: 4px 8px; }
QListWidget::item:selected { background: $hover; color: $cream; }
QHeaderView { background: transparent; }
QHeaderView::section {
    background: transparent; border: none; border-bottom: 1px solid $line; color: $muted;
    font-size: 9pt; font-weight: 600; padding: 9px 10px;
}

/* Scrolling */
QScrollArea, #scrollContent { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; margin: 2px; width: 12px; }
QScrollBar:horizontal { background: transparent; height: 12px; margin: 2px; }
QScrollBar::handle { background: #3A5669; border-radius: 4px; min-height: 32px; min-width: 32px; }
QScrollBar::handle:hover { background: #557489; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
""")
