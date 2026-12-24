"""Important Links page: a library of saved web addresses, and its form."""

from collections import Counter
from collections.abc import Callable
from datetime import date, datetime

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from taskhub.core.links import InvalidLinkError, SavedLink, find_duplicate, normalize_link
from taskhub.database.link_repository import LinkRepository
from taskhub.ui.formatting import format_date
from taskhub.ui.icons import dot, icon
from taskhub.ui.record_dialog import RecordDialog, notes_edit
from taskhub.ui.theme import MINT, MUTED, RAISED, SURFACE, YELLOW, category_colors
from taskhub.ui.widgets import (
    ClickableFrame,
    ElidedLabel,
    Lifting,
    button,
    icon_chip,
    picture,
    plain_label,
    set_state,
)

_CATEGORY_ICONS = {
    "Contractor Services": "briefcase",
    "Profiling": "profile",
    "RT Engagement": "users",
    "Data Analytics": "chart",
}
_COPIED_MS = 1500


class LinksPage(QWidget):
    """Saves changes itself. No other page shows links."""

    def __init__(self, links: LinkRepository, today: date) -> None:
        super().__init__()
        self._repository = links
        self._today = today
        self._links: list[SavedLink] = []
        self._category: str | None = None  # None shows every category
        self._categories = links.list_categories()
        self._colors = category_colors(self._categories)

        self.tiles = {
            name: _CategoryTile(name, self._colors[name]) for name in self._categories
        }
        tiles = QHBoxLayout()
        tiles.setSpacing(12)
        for name, tile in self.tiles.items():
            tile.activated.connect(lambda name=name: self._toggle_category(name))
            tiles.addWidget(tile, stretch=1)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search names and descriptions (Ctrl+F)")
        self.search.setAccessibleName("Search links")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search", MUTED), QLineEdit.ActionPosition.LeadingPosition)
        self.search.textChanged.connect(self._apply_filter)
        self.clear_button = button("Clear filters", "x")
        self.clear_button.clicked.connect(self.clear_filters)
        self.add_button = button("Add link", "plus", "primary")
        self.add_button.clicked.connect(self.add)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(10)
        toolbar.addWidget(self.search, stretch=1)
        toolbar.addWidget(self.clear_button)
        toolbar.addWidget(self.add_button)

        self._sections: dict[str, _Section] = {}
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.empty = _EmptyState()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 4, 24, 24)
        layout.setSpacing(14)
        layout.addLayout(tiles)
        layout.addLayout(toolbar)
        layout.addWidget(self._scroll, stretch=1)
        layout.addWidget(self.empty, stretch=1)

    def refresh(self, today: date) -> None:
        """Show what is currently stored."""
        self._today = today
        self._links = self._repository.list_all()
        position = self._scroll.verticalScrollBar().value()

        content = QWidget(objectName="scrollContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)
        self._sections = {}
        for name in self._categories:
            in_category = [link for link in self._links if link.category == name]
            section = _Section(
                name,
                self._colors[name],
                [self._create_card(link) for link in in_category],
            )
            self._sections[name] = section
            layout.addWidget(section)
        layout.addStretch()
        self._scroll.setWidget(content)  # deletes the previous content
        self._apply_filter()

        # The scroll range is only known after the new cards are laid out.
        scroll_bar = self._scroll.verticalScrollBar()
        QTimer.singleShot(0, scroll_bar, lambda: scroll_bar.setValue(position))

    def visible_links(self) -> list[SavedLink]:
        return [
            link
            for link in self._links
            if self._category in (None, link.category) and link.matches(self.search.text())
        ]

    def clear_filters(self) -> None:
        self._category = None
        self.search.clear()
        self._apply_filter()

    def add(self) -> None:
        dialog = LinkDialog(
            self, self._categories, self._links, self._today, category=self._category
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            link = dialog.value()
            self._repository.save(link)
            # Otherwise the new link could be hidden, as if it had not been saved.
            if self._category not in (None, link.category) or not link.matches(self.search.text()):
                self.clear_filters()
            self.refresh(self._today)
        dialog.deleteLater()

    def edit(self, link: SavedLink) -> None:
        dialog = LinkDialog(self, self._categories, self._links, self._today, link)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        if dialog.delete_confirmed:
            self._repository.delete(link.id)
            self.refresh(self._today)
        elif accepted and dialog.value() != link:
            self._repository.save(dialog.value())
            self.refresh(self._today)
        dialog.deleteLater()

    def open_in_browser(self, link: SavedLink) -> None:
        if not QDesktopServices.openUrl(QUrl(link.url)):
            QMessageBox.warning(
                self,
                "Open link",
                "Windows could not open this link in your browser. "
                "Copy the link and paste it into the browser instead.",
            )

    def _create_card(self, link: SavedLink) -> "LinkCard":
        card = LinkCard(link, self._colors[link.category], self._today)
        card.activated.connect(lambda: self.open_in_browser(link))
        # Editing rebuilds the list and deletes this card. A queued connection
        # delays that until the card's own event has finished.
        card.edit_requested.connect(self.edit, Qt.ConnectionType.QueuedConnection)
        return card

    def _toggle_category(self, name: str) -> None:
        self._category = None if self._category == name else name
        self._apply_filter()
        self._scroll.verticalScrollBar().setValue(0)

    def _apply_filter(self) -> None:
        text = self.search.text()
        visible = self.visible_links()
        visible_ids = {link.id for link in visible}
        for section in self._sections.values():
            section.show_only(visible_ids)

        totals = Counter(link.category for link in self._links)
        matching = Counter(link.category for link in self._links if link.matches(text))
        for name, tile in self.tiles.items():
            tile.show_state(matching[name], totals[name], selected=name == self._category)

        self.clear_button.setEnabled(bool(text.strip() or self._category))
        self._scroll.setVisible(bool(visible))
        self.empty.setVisible(not visible)
        if not visible:
            self._explain_empty_list()

    def _explain_empty_list(self) -> None:
        if not self._links and not self._category:
            self.empty.show_message(
                "link",
                YELLOW,
                "Build your links library",
                "Keep the documents you rely on in one place. Copy a document's address "
                "from your browser, then add it here with a name and a category.",
                "Add your first link",
                self.add,
            )
        elif self._category and not any(link.category == self._category for link in self._links):
            self.empty.show_message(
                _CATEGORY_ICONS.get(self._category, "link"),
                self._colors[self._category],
                f"No {self._category} links yet",
                "Save the process documents, trackers and training pages you use for this area.",
                "Add a link",
                self.add,
            )
        else:
            where = f" in {self._category}" if self._category else ""
            self.empty.show_message(
                "search",
                MUTED,
                f"No matching links{where}",
                "Try fewer or different words. The search looks at names and descriptions.",
                "Clear filters",
                self.clear_filters,
            )


class _CategoryTile(Lifting, ClickableFrame):
    """A category with its number of links. Click it to show only that category."""

    def __init__(self, name: str, color: str) -> None:
        super().__init__("linkCategory")
        self._name = name
        self.count = QLabel(objectName="secondary")
        texts = QVBoxLayout()
        texts.setSpacing(1)
        texts.addWidget(ElidedLabel(name, "rowTitle"))
        texts.addWidget(self.count)
        layout = QHBoxLayout(self)
        layout.setSpacing(11)
        self.set_surface(color, SURFACE, (13, 12, 10, 12), radius=12)
        layout.addWidget(icon_chip(_CATEGORY_ICONS.get(name, "link"), color, 38))
        layout.addLayout(texts, stretch=1)

    def show_state(self, matching: int, total: int, selected: bool) -> None:
        text = _count(total) if matching == total else f"{matching} of {_count(total)}"
        self.count.setText(text)
        self.setAccessibleName(f"{self._name}, {text}{', selected' if selected else ''}")
        set_state(self, "selected", selected)


class _Section(QWidget):
    """A category's heading with its links below it."""

    def __init__(self, name: str, color: str, cards: list["LinkCard"]) -> None:
        super().__init__()
        self.cards = cards
        heading = QHBoxLayout()
        heading.setContentsMargins(2, 0, 0, 0)
        heading.setSpacing(9)
        heading.addWidget(picture(dot(color)))
        heading.addWidget(QLabel(name, objectName="columnTitle"))
        heading.addStretch()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addLayout(heading)
        layout.addSpacing(4)
        for card in cards:
            layout.addWidget(card)

    def show_only(self, link_ids: set[int]) -> None:
        for card in self.cards:
            card.setVisible(card.link.id in link_ids)
        self.setVisible(any(card.link.id in link_ids for card in self.cards))


class LinkCard(Lifting, ClickableFrame):
    """One link. Click it, or press Enter, to open it in the browser."""

    edit_requested = Signal(SavedLink)

    def __init__(self, link: SavedLink, color: str, today: date) -> None:
        super().__init__("card")
        self.link = link
        self.setAccessibleName(f"{link.title}, {link.category}. Opens in the browser")

        details = [link.site, f"Added {_local_date(link.created_at, today)}"]
        if link.updated_at != link.created_at:
            details.append(f"Changed {_local_date(link.updated_at, today)}")
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(ElidedLabel(link.title, "cardTitle"))
        if link.notes:
            texts.addWidget(ElidedLabel(" ".join(link.notes.split()), "secondary"))
        texts.addWidget(ElidedLabel("  ·  ".join(details), "cardDetail"))

        self.open_button = button("Open", "external")
        self.open_button.setToolTip("Open in the browser")
        self.open_button.clicked.connect(self.activated)
        self.copy_button = _icon_button("copy", "Copy link")
        self.copy_button.clicked.connect(self._copy)
        self.edit_button = _icon_button("edit", "Edit or delete")
        self.edit_button.clicked.connect(lambda: self.edit_requested.emit(link))

        layout = QHBoxLayout(self)
        layout.setSpacing(8)
        self.set_surface(color, RAISED, (14, 11, 12, 11))
        layout.addWidget(icon_chip("link", color))
        layout.addSpacing(5)
        layout.addLayout(texts, stretch=1)
        layout.addSpacing(6)
        for each in (self.open_button, self.copy_button, self.edit_button):
            layout.addWidget(each)

    def _copy(self) -> None:
        QApplication.clipboard().setText(self.link.url)
        self.copy_button.setIcon(icon("check", MINT))
        self.copy_button.setToolTip("Copied")
        QTimer.singleShot(_COPIED_MS, self.copy_button, self._reset_copy_button)

    def _reset_copy_button(self) -> None:
        self.copy_button.setIcon(icon("copy"))
        self.copy_button.setToolTip("Copy link")


class _EmptyState(QFrame):
    """Fills the space of the list, and says what to do when it is empty."""

    def __init__(self) -> None:
        super().__init__(objectName="panel")
        self._action: Callable[[], None] | None = None
        self._chip = QVBoxLayout()
        self.title = QLabel(objectName="sectionTitle")
        self._text = plain_label("", "secondary", wrap=True)
        self._text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._text.setFixedWidth(430)
        self.button = QPushButton()
        self.button.clicked.connect(lambda: self._action())

        center = Qt.AlignmentFlag.AlignHCenter
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(8)
        layout.addStretch()
        layout.addLayout(self._chip)
        layout.addSpacing(6)
        layout.addWidget(self.title, alignment=center)
        layout.addWidget(self._text, alignment=center)
        layout.addSpacing(8)
        layout.addWidget(self.button, alignment=center)
        layout.addStretch()

    def show_message(
        self,
        icon_name: str,
        color: str,
        title: str,
        text: str,
        button_text: str,
        action: Callable[[], None],
    ) -> None:
        if previous := self._chip.takeAt(0):
            previous.widget().deleteLater()
        self._chip.addWidget(
            icon_chip(icon_name, color, 52), alignment=Qt.AlignmentFlag.AlignHCenter
        )
        self.title.setText(title)
        self._text.setText(text)
        self._text.setFixedHeight(self._text.heightForWidth(self._text.width()))
        self.button.setText(button_text)
        self._action = action


class LinkDialog(RecordDialog):
    """Only closes with "Save" if the address is valid."""

    def __init__(
        self,
        parent: QWidget,
        categories: list[str],
        saved_links: list[SavedLink],
        today: date,
        link: SavedLink | None = None,
        category: str | None = None,
    ) -> None:
        super().__init__(parent, "link", "link", is_new=link is None)
        self._link = link
        self._saved_links = saved_links

        self.title = QLineEdit()
        self.title.setPlaceholderText("Such as: Contractor onboarding checklist")
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://")
        self.error = plain_label("", "error", wrap=True)
        self.error.hide()
        self.category = QComboBox()
        self.category.setPlaceholderText("Choose a category")
        self.category.addItems(categories)
        self.category.setCurrentIndex(categories.index(category) if category else -1)
        self.notes = notes_edit()
        if link:
            self.title.setText(link.title)
            self.url.setText(link.url)
            self.url.setCursorPosition(0)
            self.category.setCurrentText(link.category)
            self.notes.setPlainText(link.notes or "")

        address = QVBoxLayout()
        address.setSpacing(5)
        address.addWidget(self.url)
        address.addWidget(self.error)
        self.form.add_row(("&Name", self.title))
        self.form.add_row(("Web address", address))
        self.form.add_row(("&Category", self.category))
        self.form.add_row(("&Description (optional)", self.notes))
        if link:
            added = _local_date(link.created_at, today)
            changed = _local_date(link.updated_at, today)
            history = QLabel(f"Added {added}  ·  Last changed {changed}", objectName="secondary")
            self.form.add_row(("", history))
        self.url.setAccessibleName("Web address")

        self.title.textChanged.connect(self._update_controls)
        self.url.textChanged.connect(self._update_controls)
        self.url.textChanged.connect(self.error.hide)
        self.category.currentIndexChanged.connect(self._update_controls)
        self._update_controls()
        self.title.setFocus()

    def value(self) -> SavedLink:
        """Return the link. Raises InvalidLinkError if the address is not valid."""
        return SavedLink(
            title=self.title.text().strip(),
            url=normalize_link(self.url.text()),
            category=self.category.currentText(),
            notes=self.notes.toPlainText().strip() or None,
            created_at=self._link.created_at if self._link else None,
            updated_at=self._link.updated_at if self._link else None,
            id=self._link.id if self._link else None,
        )

    def accept(self) -> None:
        try:
            link = self.value()
        except InvalidLinkError as error:
            self.error.setText(str(error))
            self.error.show()
            self.adjustSize()  # makes room for the explanation
            self.url.setFocus()
            return
        is_new_address = self._link is None or link.url != self._link.url
        duplicate = find_duplicate(link, self._saved_links) if is_new_address else None
        if duplicate is None or self._confirm_duplicate(duplicate):
            super().accept()

    def _confirm_duplicate(self, duplicate: SavedLink) -> bool:
        message = QMessageBox(
            QMessageBox.Icon.Question,
            "Link already saved",
            f"This address is already saved as “{duplicate.title}” in {duplicate.category}.\n\n"
            "Save it again anyway?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel,
            self,
        )
        message.setTextFormat(Qt.TextFormat.PlainText)
        message.setDefaultButton(QMessageBox.StandardButton.Cancel)
        answer = message.exec()
        message.deleteLater()
        return answer == QMessageBox.StandardButton.Save

    def _update_controls(self) -> None:
        self.save_button.setEnabled(
            bool(self.title.text().strip() and self.url.text().strip())
            and self.category.currentIndex() >= 0
        )


def _icon_button(icon_name: str, name: str) -> QPushButton:
    result = button("", icon_name, "arrow")
    result.setAccessibleName(name)
    result.setToolTip(name)
    return result


def _count(links: int) -> str:
    return "1 link" if links == 1 else f"{links} links"


def _local_date(moment: datetime, today: date) -> str:
    return format_date(moment.astimezone().date(), today)
