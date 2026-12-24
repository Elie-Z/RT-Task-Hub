"""Window for what a calendar sync leaves for the user to decide."""

from datetime import date

from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from taskhub.core.session_import import Review, ReviewKind
from taskhub.database.session_import import SessionImport
from taskhub.ui.formatting import format_date
from taskhub.ui.forms import button_row, dialog_layout
from taskhub.ui.widgets import plain_label

_ANSWERS = {  # accept, decline
    ReviewKind.UNCLEAR: ("Add as session", "Ignore"),
    ReviewKind.CHANGED: ("Use the calendar's", "Keep mine"),
    ReviewKind.MISSING: ("Remove card…", "Keep card"),
}


class ReviewDialog(QDialog):
    """Carries out each decision immediately, and closes after the last one."""

    def __init__(self, parent: QWidget, session_import: SessionImport, today: date) -> None:
        super().__init__(parent)
        self._import = session_import
        self._today = today
        self.setWindowTitle("Check calendar changes")
        self.setMinimumWidth(600)

        self._rows = QWidget()
        close_button = QPushButton("Decide later")
        close_button.setAutoDefault(False)
        close_button.clicked.connect(self.reject)
        self._layout = dialog_layout(
            self, "calendar", "Nothing on your board changes until you choose."
        )
        self._layout.addWidget(self._rows)
        self._layout.addLayout(button_row((), (close_button,)))
        self._show_reviews()

    def _show_reviews(self) -> None:
        rows = QWidget()
        layout = QVBoxLayout(rows)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        reviews = self._import.list_reviews(self._today)
        for review in reviews:
            layout.addWidget(self._create_row(review))
        self._layout.replaceWidget(self._rows, rows)
        self._rows.hide()
        self._rows.deleteLater()
        self._rows = rows
        if not reviews:
            self.accept()

    def _create_row(self, review: Review) -> QFrame:
        frame = QFrame(objectName="panel")
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(plain_label(review.title, "rowTitle", wrap=True))
        texts.addWidget(plain_label(describe_review(review, self._today), "secondary", wrap=True))
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)
        layout.addLayout(texts, stretch=1)
        for text, accepted in zip(_ANSWERS[review.kind], (True, False), strict=True):
            answer = QPushButton(text)
            answer.setAutoDefault(False)
            answer.setAccessibleName(f"{text}: {review.title}")
            answer.clicked.connect(
                lambda _, accepted=accepted: self._answer(review, accepted)
            )
            layout.addWidget(answer)
        return frame

    def _answer(self, review: Review, accepted: bool) -> None:
        if accepted and review.kind == ReviewKind.MISSING and not self._confirm_removal():
            return
        self._import.answer(review, accepted, self._today)
        self._show_reviews()

    def _confirm_removal(self) -> bool:
        answer = QMessageBox.question(
            self,
            "Remove card",
            "Delete this card with its notes, log and action plan? This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return answer == QMessageBox.StandardButton.Yes


def describe_review(review: Review, today: date) -> str:
    day = format_date(review.day, today) if review.day else "no date"
    if review.kind == ReviewKind.UNCLEAR:
        return f"{day}. Is this a coaching session?"
    if review.kind == ReviewKind.MISSING:
        return f"{day}. This event is no longer in your calendar."
    changes = []
    if review.new_title:
        changes.append(f"is now called “{review.new_title}”")
    if review.new_day:
        changes.append(f"is now on {format_date(review.new_day, today)}")
    return f"{day} on your card. In your calendar it {' and '.join(changes)}."
