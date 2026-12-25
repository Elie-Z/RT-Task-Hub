import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from taskhub.core.links import InvalidLinkError, SavedLink, find_duplicate, normalize_link
from taskhub.database import migrations
from taskhub.database.connection import open_database
from taskhub.database.link_repository import LinkRepository
from taskhub.database.migrations import MIGRATIONS
from taskhub.ui.links_page import LinkDialog
from tests.test_ui import app, create_window, during_dialog  # noqa: F401

CATEGORIES = ["Contractor Services", "Profiling", "RT Engagement", "Data Analytics"]
SHAREPOINT = "https://acme.sharepoint.com/:w:/r/sites/Ops/Guide.docx"


@pytest.fixture
def connection(db_path):
    with closing(open_database(db_path)) as connection:
        yield connection


@pytest.fixture
def links(connection):
    return LinkRepository(connection)


@pytest.fixture
def page(app, connection):  # noqa: F811
    window = create_window(connection)
    window.show()
    window.page_buttons.button(6).click()
    QTest.qWait(20)
    yield window.links_page
    window.close()
    window.deleteLater()
    QTest.qWait(0)


@pytest.fixture
def opened(monkeypatch):
    urls = []
    monkeypatch.setattr(
        QDesktopServices, "openUrl", lambda url: urls.append(url.toEncoded().data()) or True
    )
    return urls


def link(title="Guide", url="https://example.com/guide", category="Profiling", **details):
    return SavedLink(title, url, category, **details)


def shown(page):
    """The links whose cards can be seen, top to bottom."""
    return [
        card.link.title
        for section in page._sections.values()
        for card in section.cards
        if card.isVisible()
    ]


def card(page, title):
    return next(c for s in page._sections.values() for c in s.cards if c.link.title == title)


def fill(title, url, category=None, notes=""):
    def act(dialog):
        dialog.title.setText(title)
        dialog.url.setText(url)
        if category:
            dialog.category.setCurrentText(category)
        dialog.notes.setPlainText(notes)
        dialog.save_button.click()

    return act


# Addresses


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("  https://example.com/a  ", "https://example.com/a"),
        ("example.com/a", "https://example.com/a"),
        ("example.com:8080/a", "https://example.com:8080/a"),
        ("http://intranet/handbook", "http://intranet/handbook"),
        ("https://10.0.0.5/x", "https://10.0.0.5/x"),
        ("https://[::1]/x", "https://[::1]/x"),
        ("https://a.com/Shared Documents/x.docx", "https://a.com/Shared%20Documents/x.docx"),
        ("https://a.com/x%2Fy?u=https://b.com#top", "https://a.com/x%2Fy?u=https://b.com#top"),
        ("https://a.com/long\r\npath\u200b", "https://a.com/longpath"),
        ("https://münchen.de/ü", "https://münchen.de/ü"),
    ],
)
def test_usable_addresses_are_completed(typed, expected):
    assert normalize_link(typed) == expected


@pytest.mark.parametrize(
    "typed",
    [
        "",
        "   ",
        "handbook",
        "the handbook",
        "https://",
        "https:///path",
        "https://a b.com",
        "https://a..com",
        "https://a.com:port",
        "https://[broken",
        "https://a.com https://b.com",
        "Guide: https://a.com",
        "javascript:alert(1)",
        "file:///C:/Windows/notepad.exe",
        "C:\\Documents\\guide.docx",
        "\\\\server\\share\\guide.docx",
        "mailto:someone@example.com",
        "someone@example.com",
        "https://name:secret@example.com",
        "ms-word:ofe|u|https://a.com/x.docx",
    ],
)
def test_unusable_addresses_are_rejected(typed):
    with pytest.raises(InvalidLinkError):
        normalize_link(typed)


@pytest.mark.parametrize(
    ("first", "second", "same"),
    [
        ("https://example.com/a", "http://www.EXAMPLE.com/a/", True),
        ("https://example.com/a", "https://example.com/A", False),
        ("https://example.com/a?id=1", "https://example.com/a?id=2", False),
        ("https://example.com/a#one", "https://example.com/a#two", False),
        (f"{SHAREPOINT}?d=1&csf=1&web=1&e=abc", f"{SHAREPOINT.lower()}?d=1&e=xyz", True),
        (f"{SHAREPOINT}?d=1", f"{SHAREPOINT}?d=2", False),
        ("https://example.com/?e=1", "https://example.com/?e=2", False),
    ],
)
def test_finding_duplicates(first, second, same):
    saved = link(url=first, id=1)
    assert find_duplicate(link(url=second), [saved]) == (saved if same else None)
    assert find_duplicate(saved, [saved]) is None


# Storage


def test_categories_are_added_once(db_path):
    for _ in range(3):
        with closing(open_database(db_path)) as connection:
            assert LinkRepository(connection).list_categories() == CATEGORIES


def test_link_survives_a_restart_and_can_be_changed_and_deleted(db_path):
    before = datetime.now(UTC)
    with closing(open_database(db_path)) as connection:
        LinkRepository(connection).save(link("Prüfung", notes="a\nb"))

    with closing(open_database(db_path)) as connection:
        links = LinkRepository(connection)
        (stored,) = links.list_all()
        assert (stored.title, stored.url) == ("Prüfung", "https://example.com/guide")
        assert (stored.category, stored.notes) == ("Profiling", "a\nb")
        assert before <= stored.created_at == stored.updated_at <= datetime.now(UTC)

        links.save(link("New", "https://b.com", "Data Analytics", id=stored.id))
        (changed,) = links.list_all()
        assert (changed.title, changed.category, changed.notes) == ("New", "Data Analytics", None)
        assert changed.created_at == stored.created_at < changed.updated_at
        links.delete(stored.id)
        assert links.list_all() == []


@pytest.mark.parametrize("invalid", [{"title": " "}, {"url": " "}, {"category": "Other"}])
def test_incomplete_links_are_not_stored(links, invalid):
    with pytest.raises(sqlite3.IntegrityError):
        links.save(link(**invalid))
    assert links.list_all() == []


def test_upgrading_the_previous_version_keeps_every_record(db_path, monkeypatch):
    def contents(connection):
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE '%link%' "
            "AND name <> 'sqlite_sequence' ORDER BY name"
        ).fetchall()
        return {
            name: [tuple(row) for row in connection.execute(f"SELECT * FROM {name}")]
            for (name,) in tables
        }

    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", MIGRATIONS[:7])
        with closing(open_database(db_path)) as connection:
            connection.execute("UPDATE tasks SET notes = 'Mine' WHERE id = 1")
            connection.execute("INSERT INTO team_members (name) VALUES ('Ana')")
            before = contents(connection)

    monkeypatch.setattr(migrations, "MIGRATIONS", MIGRATIONS[:8])  # only the step for links
    with closing(open_database(db_path)) as connection:
        assert contents(connection) == before
        assert LinkRepository(connection).list_categories() == CATEGORIES
    assert len(list(db_path.parent.glob("taskhub-backup-v7-*.db"))) == 1


# Page


def test_new_library_shows_every_category_and_how_to_start(page, links):
    assert list(page.tiles) == CATEGORIES
    assert [tile.count.text() for tile in page.tiles.values()] == ["0 links"] * 4
    assert page.empty.isVisible()

    during_dialog(fill("Guide", "example.com", "Profiling", "How to"))
    page.empty.button.click()
    (stored,) = links.list_all()
    assert (stored.title, stored.url, stored.notes) == ("Guide", "https://example.com", "How to")
    assert shown(page) == ["Guide"]
    assert not page.empty.isVisible()
    assert page.tiles["Profiling"].count.text() == "1 link"


def test_form_needs_name_address_and_category(page):
    dialog = LinkDialog(page, CATEGORIES, [], date.today())
    for field, value in ((dialog.title, "Guide"), (dialog.url, "example.com")):
        field.setText(value)
        assert not dialog.save_button.isEnabled()
    dialog.category.setCurrentText("Profiling")
    assert dialog.save_button.isEnabled()
    dialog.title.setText("  ")
    assert not dialog.save_button.isEnabled()
    dialog.deleteLater()


def test_invalid_address_keeps_the_form_open_with_an_explanation(page, links):
    def act(dialog):
        fill("Guide", "not an address", "Profiling")(dialog)
        assert dialog.isVisible()
        assert "not a complete web address" in dialog.error.text()
        assert dialog.error.isVisible()
        dialog.url.setText("example.com")
        assert not dialog.error.isVisible()
        dialog.save_button.click()

    during_dialog(act)
    page.add_button.click()
    assert [stored.url for stored in links.list_all()] == ["https://example.com"]


@pytest.mark.parametrize(("answer", "count"), [("Cancel", 1), ("Save", 2)])
def test_saving_the_same_address_again_asks_first(page, links, monkeypatch, answer, count):
    links.save(link())
    page.refresh(date.today())
    questions = []
    monkeypatch.setattr(
        QMessageBox,
        "exec",
        lambda box: questions.append(box.text()) or QMessageBox.StandardButton[answer],
    )
    during_dialog(fill("Copy", "http://example.com/guide/", "Data Analytics"))
    page.add_button.click()
    assert "“Guide” in Profiling" in questions[0]
    assert len(links.list_all()) == count


def test_editing_and_deleting(page, links, monkeypatch):
    links.save(link())
    page.refresh(date.today())
    (stored,) = links.list_all()

    during_dialog(lambda dialog: dialog.save_button.click())
    card(page, "Guide").edit_button.click()
    QTest.qWait(150)
    assert links.list_all() == [stored]  # saving without changes is not a change

    during_dialog(lambda dialog: (dialog.title.setText("Renamed"), dialog.save_button.click()))
    card(page, "Guide").edit_button.click()
    QTest.qWait(150)
    assert shown(page) == ["Renamed"]

    answers = [QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Yes]
    monkeypatch.setattr(QMessageBox, "question", lambda *args: answers.pop(0))
    during_dialog(lambda dialog: dialog._confirm_delete())
    card(page, "Renamed").edit_button.click()
    QTest.qWait(150)
    assert len(links.list_all()) == 1
    during_dialog(lambda dialog: dialog._confirm_delete())
    card(page, "Renamed").edit_button.click()
    QTest.qWait(150)
    assert links.list_all() == []
    assert page.empty.isVisible()


def test_search_and_category_filter(page, links):
    links.save(link("Onboarding guide", category="Contractor Services"))
    links.save(link("Dashboard", category="Data Analytics", notes="Weekly onboarding numbers"))
    links.save(link("Alpha", category="Data Analytics"))
    page.refresh(date.today())
    assert shown(page) == ["Onboarding guide", "Alpha", "Dashboard"]

    page.search.setText("ONBOARDING")
    assert shown(page) == ["Onboarding guide", "Dashboard"]
    assert page.tiles["Data Analytics"].count.text() == "1 of 2 links"
    QTest.mouseClick(page.tiles["Data Analytics"], Qt.MouseButton.LeftButton)
    assert shown(page) == ["Dashboard"]
    page.search.setText("onboarding numbers weekly")
    assert shown(page) == ["Dashboard"]
    page.search.setText("missing")
    assert shown(page) == []
    assert page.empty.title.text() == "No matching links in Data Analytics"
    page.empty.button.click()
    assert len(shown(page)) == 3
    assert not page.clear_button.isEnabled()

    QTest.mouseClick(page.tiles["Profiling"], Qt.MouseButton.LeftButton)
    assert page.empty.title.text() == "No Profiling links yet"
    QTest.mouseClick(page.tiles["Profiling"], Qt.MouseButton.LeftButton)
    assert len(shown(page)) == 3


def test_new_link_uses_the_open_category_and_is_never_hidden(page):
    QTest.mouseClick(page.tiles["Profiling"], Qt.MouseButton.LeftButton)
    during_dialog(fill("One", "one.com"))
    page.add_button.click()
    assert shown(page) == ["One"]
    during_dialog(fill("Two", "two.com", "RT Engagement"))
    page.add_button.click()
    assert shown(page) == ["One", "Two"]


def test_opening_in_the_browser(page, links, opened, monkeypatch):
    address = f"{SHAREPOINT}?d=w%2F1&e=a%20b"
    links.save(link(url=address))
    page.refresh(date.today())
    guide = card(page, "Guide")
    guide.open_button.click()
    QTest.mouseClick(guide, Qt.MouseButton.LeftButton)
    QTest.keyClick(guide, Qt.Key.Key_Return)
    assert opened == [address.encode()] * 3

    warnings = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: False)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    guide.open_button.click()
    assert len(warnings) == 1


def test_copying_does_not_open_the_link(page, links, opened):
    links.save(link())
    page.refresh(date.today())
    guide = card(page, "Guide")
    QTest.mouseClick(guide.copy_button, Qt.MouseButton.LeftButton)
    assert QApplication.clipboard().text() == "https://example.com/guide"
    assert guide.copy_button.toolTip() == "Copied"
    assert opened == []


def test_find_shortcut_searches_the_links_on_this_page(page):
    window = page.window()
    window.activateWindow()
    QTest.keyClick(window, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert window.pages.currentWidget() is page
    assert window.focusWidget() is page.search
