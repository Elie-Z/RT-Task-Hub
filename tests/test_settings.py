from contextlib import closing
from datetime import datetime
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QDesktopServices, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox, QPushButton

from taskhub.config import database_path
from taskhub.core.session_import import ImportMode
from taskhub.database.calendar_repository import CalendarRepository
from taskhub.database.category_repository import CategoryRepository
from taskhub.database.connection import open_database
from taskhub.ui.settings_page import DataLocation
from tests.test_ui import app, create_window  # noqa: F401


@pytest.fixture
def connection(db_path):
    with closing(open_database(db_path)) as connection:
        yield connection


@pytest.fixture
def window(app, connection):  # noqa: F811
    window = create_window(connection)
    window.show()
    window.open_settings()
    QTest.qWait(20)
    yield window
    window.close()
    window.deleteLater()
    QTest.qWait(0)


@pytest.fixture
def opened(monkeypatch):
    folders = []
    monkeypatch.setattr(
        QDesktopServices, "openUrl", lambda url: folders.append(Path(url.toLocalFile())) or True
    )
    return folders


def test_the_calendar_button_of_the_week_leads_to_the_settings(window):
    window.page_buttons.button(0).click()
    next(
        b for b in window.dashboard.week.findChildren(QPushButton) if b.text().strip() == "Calendars"
    ).click()
    assert window.pages.currentWidget() is window.settings_page
    assert window.page_buttons.checkedButton().accessibleName() == "Settings"


def test_the_path_leads_from_the_drive_to_the_database(app, opened):  # noqa: F811
    location = DataLocation(Path(r"C:\Users\A & <b>\RT Task Hub\taskhub.db"))
    assert "A &amp; &lt;b&gt;" in location.path.text()
    assert location.path.accessibleName() == r"Stored in C:\Users\A & <b>\RT Task Hub\taskhub.db"
    for index in ("0", "2", "3"):
        location.path.linkActivated.emit(index)
    location.open_button.click()
    folder = Path(r"C:\Users\A & <b>\RT Task Hub")
    assert opened == [Path("C:/"), folder.parent, folder, folder]
    location.deleteLater()


def test_the_page_shows_and_copies_the_real_path(window, opened):
    data = window.settings_page.data
    data.copy_button.click()
    assert QApplication.clipboard().text() == str(database_path())
    assert data.copy_button.text() == " Copied"
    QTest.qWait(1700)
    assert data.copy_button.text() == " Copy path"


def test_a_folder_that_cannot_be_opened_is_reported(window, monkeypatch):
    warnings = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: False)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[-1]))
    window.settings_page.data.open_button.click()
    assert str(database_path().parent) in warnings[0]


def test_a_new_category_is_selected_and_reaches_the_board(window, connection, monkeypatch):
    settings = window.settings_page.categories
    answers = iter([("Training", True), ("", False)])
    monkeypatch.setattr(QInputDialog, "getText", lambda *args: next(answers))
    settings.add()
    assert settings.list.currentItem().text() == "Training"
    assert window.board.filters.category.findText("Training") > 0
    settings.rename_selected()  # cancelled
    assert settings.list.currentItem().text() == "Training"
    assert CategoryRepository(connection).list_names()[-1] == "Training"


def test_removing_a_calendar_removes_its_events(window, connection, monkeypatch):
    calendars = CalendarRepository(connection)
    calendars.add_calendar("Work", "https://example.com/a.ics", None)
    settings = window.settings_page.calendars
    settings.reload()
    refreshed = []
    settings.changed.connect(lambda: refreshed.append(datetime.now()))
    answers = [QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Yes]
    monkeypatch.setattr(QMessageBox, "question", lambda *args: answers.pop(0))
    settings.remove_button.click()
    assert len(calendars.list_calendars()) == 1 and not refreshed
    settings.remove_button.click()
    assert calendars.list_calendars() == [] and len(refreshed) == 1
    assert not settings.remove_button.isEnabled()


def test_scrolling_over_a_choice_does_not_change_it(window, connection):
    calendars = CalendarRepository(connection)
    calendars.add_calendar("Work", "https://example.com/a.ics", None)
    settings = window.settings_page.calendars
    settings.reload()
    settings.imports.setFocus()
    center = QPointF(settings.imports.rect().center())
    wheel = QWheelEvent(
        center,
        settings.imports.mapToGlobal(center),
        QPoint(),
        QPoint(0, -120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(settings.imports, wheel)
    assert settings.imports.currentIndex() == 0
    assert calendars.list_calendars()[0].imports == ImportMode.NONE
