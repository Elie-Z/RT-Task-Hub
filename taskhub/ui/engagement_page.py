"""Engagement page: activities for the RTs and who takes part, and the form for an activity."""

from dataclasses import replace
from datetime import date, timedelta

from PySide6.QtCore import QSignalBlocker, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from taskhub.core.engagement import (
    Activity,
    Attendance,
    Participant,
    Participation,
    count_attendance,
)
from taskhub.core.links import InvalidLinkError, normalize_link
from taskhub.database.engagement_repository import EngagementRepository
from taskhub.database.team_repository import TeamRepository
from taskhub.ui.formatting import format_date
from taskhub.ui.forms import optional
from taskhub.ui.members_dialog import MembersDialog
from taskhub.ui.record_dialog import RecordDialog, date_edit, notes_edit
from taskhub.ui.record_table import RecordTable, record_panel
from taskhub.ui.theme import APRICOT, CORAL, MINT, MUTED, SKY
from taskhub.ui.widgets import button, plain_label

_DAYS_UNTIL_THE_ACTIVITY = 7
_DAYS_UNTIL_THE_FOLLOW_UP = 3
_COPIED_MS = 1500

_STATUS_COLORS = {
    Participation.NOT_CONTACTED: APRICOT,
    Participation.SENT: SKY,
    Participation.CONFIRMED: MINT,
    Participation.TOOK_PART: MINT,
    Participation.DECLINED: MUTED,
    Participation.NOT_INCLUDED: MUTED,
}
# What usually happens next with an RT, and what the button for it says
_NEXT = {
    Participation.NOT_CONTACTED: (Participation.SENT, "Mark as sent"),
    Participation.SENT: (Participation.CONFIRMED, "Confirm"),
    Participation.CONFIRMED: (Participation.TOOK_PART, "Took part"),
}


class EngagementPage(QWidget):
    """Shows the activities, and below them the RTs of the selected one.

    Saves changes itself and reports them, so other pages can update.
    """

    changed = Signal()

    def __init__(
        self, engagement: EngagementRepository, team: TeamRepository, today: date
    ) -> None:
        super().__init__()
        self._engagement = engagement
        self._team = team
        self._today = today
        self._activities: list[Activity] = []
        self._attendance: dict[int, Attendance] = {}

        self.table = RecordTable(
            ("Activity", "Date", "Answers", "Follow-up", "Status"),
            flexible=("Activity",),
            empty_text="No open activities",
            row_height=56,
        )
        self.table.show_below(0, (1, 2))
        self.table.open_requested.connect(self.open)
        self.table.itemSelectionChanged.connect(self._show_participants)
        self.summary = QLabel(objectName="secondary")
        self.show_finished = QCheckBox("Show finished")
        self.show_finished.toggled.connect(self._show_activities)
        self.add_button = button("Add activity", "plus")
        self.add_button.clicked.connect(self.add)
        self.copy_button = self.table.add_action("Copy message", "copy", self._copy_message)
        self.link_button = self.table.add_action(
            "Open link", "external", self._open_link, lambda activity: bool(activity.link)
        )
        self.table.add_action("Edit", "edit", self.open)
        self.finish_button = self.table.add_action(
            "Finish",
            "check",
            lambda activity: self._set_finished(activity, True),
            lambda activity: not activity.finished,
        )
        self.reopen_button = self.table.add_action(
            "Reopen",
            "repeat",
            lambda activity: self._set_finished(activity, False),
            lambda activity: activity.finished,
        )
        self._copied_timer = QTimer(self)
        self._copied_timer.setSingleShot(True)
        self._copied_timer.setInterval(_COPIED_MS)
        self._copied_timer.timeout.connect(self._show_summary)

        self.people_table = RecordTable(
            ("RT", "Status", "Joined so far"),
            flexible=("RT",),
            empty_text="Select an activity to see its RTs",
        )
        self.people_summary = QLabel(objectName="secondary")
        self.sent_button = button("Mark all as sent", "check")
        self.sent_button.setToolTip("For everyone who has not been contacted yet")
        self.sent_button.clicked.connect(self._mark_all_sent)
        self.next_button = self.people_table.add_action(
            lambda participant: _NEXT[participant.status][1],
            "check",
            lambda participant: self._set_status(participant, _NEXT[participant.status][0]),
            lambda participant: participant.status in _NEXT,
        )
        self.status_buttons = {
            status: self.people_table.add_action(
                text,
                icon_name,
                lambda participant, status=status: self._set_status(participant, status),
                lambda participant, status=status: _is_other_choice(participant, status),
            )
            for status, text, icon_name in (
                (Participation.TOOK_PART, "Took part", "done"),
                (Participation.DECLINED, "Declined", "x"),
                (Participation.NOT_INCLUDED, "Not included in this activity", "profile"),
                (Participation.NOT_CONTACTED, "Back to not contacted", "repeat"),
            )
        }

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 4, 24, 24)
        layout.setSpacing(14)
        layout.addWidget(
            record_panel(
                "Activities", self.summary, (self.show_finished, self.add_button), self.table
            ),
            stretch=2,
        )
        layout.addWidget(
            record_panel(
                "Participation", self.people_summary, (self.sent_button,), self.people_table
            ),
            stretch=3,
        )

    def refresh(self, today: date) -> None:
        """Show what is currently stored."""
        self._today = today
        self._activities = self._engagement.list_all()
        self._attendance = count_attendance(self._activities)
        self._show_summary()
        self._show_activities()

    def count_follow_ups(self) -> int:
        return sum(a.needs_follow_up(self._today) for a in self._activities)

    def add(self) -> None:
        if not self._team.list_members():
            dialog = MembersDialog(self, self._team)
            dialog.exec()
            dialog.deleteLater()
            self.changed.emit()
        if self._team.list_members():
            self._run_dialog(ActivityDialog(self, self._today))

    def open(self, activity: Activity) -> None:
        self._run_dialog(ActivityDialog(self, self._today, activity))

    def _run_dialog(self, dialog: "ActivityDialog") -> None:
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        if dialog.delete_confirmed:
            self._engagement.delete(dialog.activity.id)
            self.changed.emit()
        elif accepted:
            activity_id = self._engagement.save(dialog.value())
            self.changed.emit()
            self._select(activity_id)
        dialog.deleteLater()

    def _select(self, activity_id: int) -> None:
        for row in range(self.table.rowCount()):
            if self.table.record(row).id == activity_id:
                self.table.selectRow(row)
                self.table.scrollToItem(self.table.item(row, 0))

    def _set_finished(self, activity: Activity, finished: bool) -> None:
        self._engagement.save(replace(activity, finished=finished))
        self.changed.emit()

    def _set_status(self, participant: Participant, status: Participation) -> None:
        activity = self.table.selected_record()
        self._engagement.set_status(activity.id, participant.id, status)
        self.changed.emit()

    def _mark_all_sent(self) -> None:
        self._engagement.mark_all_sent(self.table.selected_record().id)
        self.changed.emit()

    def _copy_message(self, activity: Activity) -> None:
        QApplication.clipboard().setText(activity.message())
        self.summary.setText("Message copied. Paste it into your chat or email.")
        self._copied_timer.start()

    def _open_link(self, activity: Activity) -> None:
        if not QDesktopServices.openUrl(QUrl(activity.link)):
            QMessageBox.warning(
                self, "Open link", "Windows could not open this link in your browser."
            )

    def _show_summary(self) -> None:
        unfinished = sum(not activity.finished for activity in self._activities)
        self.summary.setText(f"{unfinished} open, {self.count_follow_ups()} to follow up")

    def _show_activities(self) -> None:
        shown = [a for a in self._activities if not a.finished]
        if self.show_finished.isChecked():
            shown += [a for a in self._activities if a.finished][::-1]
        # Otherwise the RTs would be emptied and filled again, and lose their selection.
        with QSignalBlocker(self.table):
            self.table.show_records(shown, [self._activity_cells(a) for a in shown])
        if shown and self.table.selected_record() is None:
            self.table.selectRow(0)  # shows the participants too
        else:
            self._show_participants()

    def _show_participants(self) -> None:
        activity = self.table.selected_record()
        # Who has to be asked again comes first.
        people = sorted(
            activity.participants if activity else (),
            key=lambda p: (not p.is_waiting, p.status == Participation.NOT_INCLUDED),
        )
        self.people_table.show_records(
            people, [self._person_cells(p) for p in people], [_group(p) for p in people]
        )
        self.sent_button.setEnabled(
            activity is not None
            and not activity.finished
            and activity.count(Participation.NOT_CONTACTED) > 0
        )
        self.people_summary.setText(
            f"{activity.waiting} without an answer, "
            f"{activity.count(Participation.CONFIRMED)} confirmed, "
            f"{activity.count(Participation.TOOK_PART)} took part"
            if activity
            else ""
        )

    def _activity_cells(self, activity: Activity) -> list[tuple[str, str | None]]:
        invited = len(activity.invited)
        if activity.finished:
            answers = f"{activity.count(Participation.TOOK_PART)} of {invited} took part"
            status = ("Finished", MINT)
        else:
            answers = f"{invited - activity.waiting} of {invited} answered"
            due = activity.needs_follow_up(self._today)
            status = ("Follow up", CORAL) if due else ("Open", SKY)
        follow_up = ""
        if activity.follow_up_on and not activity.finished:
            follow_up = format_date(activity.follow_up_on, self._today)
        return [
            (activity.name, None),
            (format_date(activity.day, self._today), None),
            (answers, None),
            (follow_up, None),
            status,
        ]

    def _person_cells(self, participant: Participant) -> list[tuple[str, str | None]]:
        attendance = self._attendance.get(participant.id, Attendance())
        joined = f"{attendance.joined} of {attendance.invited}" if attendance.invited else ""
        return [
            (participant.member.name, None),
            (participant.status.value, _STATUS_COLORS[participant.status]),
            (joined, CORAL if attendance.is_rare else None),
        ]


class ActivityDialog(RecordDialog):
    """Only closes with "Save" if the link is empty or valid."""

    def __init__(self, parent: QWidget, today: date, activity: Activity | None = None) -> None:
        super().__init__(
            parent,
            "activity",
            "megaphone",
            is_new=activity is None,
            deleted_with_it=" and the answers of the RTs",
        )
        # Holds what the form does not show, such as whether it is finished.
        self.activity = activity or Activity(
            "",
            today + timedelta(_DAYS_UNTIL_THE_ACTIVITY),
            follow_up_on=today + timedelta(_DAYS_UNTIL_THE_FOLLOW_UP),
        )
        self.name = QLineEdit(self.activity.name)
        self.name.setPlaceholderText("Such as: Holiday photo contest")
        self.day = date_edit(self.activity.day)
        self.has_follow_up = QCheckBox("Set a date")
        self.has_follow_up.setChecked(self.activity.follow_up_on is not None)
        self.follow_up_on = date_edit(
            self.activity.follow_up_on or today + timedelta(_DAYS_UNTIL_THE_FOLLOW_UP)
        )
        self.instructions = notes_edit()
        self.instructions.setFixedHeight(150)
        self.instructions.setPlaceholderText("What the RTs should do, and by when")
        self.instructions.setPlainText(self.activity.instructions or "")
        self.link = QLineEdit(self.activity.link or "")
        self.link.setPlaceholderText("https://")
        self.link.setCursorPosition(0)
        self.link.setAccessibleName("Link")
        self.error = plain_label("", "error", wrap=True)
        self.error.hide()

        address = QVBoxLayout()
        address.setSpacing(5)
        address.addWidget(self.link)
        address.addWidget(self.error)
        self.form.add_row(("&Name", self.name))
        self.form.add_row(
            ("&Date", self.day), ("Follow-up", optional(self.has_follow_up, self.follow_up_on))
        )
        self.form.add_row(("&Instructions", self.instructions))
        self.form.add_row(("Link to a form or post (optional)", address))

        self.name.textChanged.connect(self._update_controls)
        self.has_follow_up.toggled.connect(self._update_controls)
        self.link.textChanged.connect(self.error.hide)
        self._update_controls()
        self.name.setFocus()

    def value(self) -> Activity:
        """Return the activity. Raises InvalidLinkError if the link is not valid."""
        has_follow_up = self.has_follow_up.isChecked()
        link = self.link.text().strip()
        return replace(
            self.activity,
            name=self.name.text().strip(),
            day=self.day.date().toPython(),
            instructions=self.instructions.toPlainText().strip() or None,
            link=normalize_link(link) if link else None,
            follow_up_on=self.follow_up_on.date().toPython() if has_follow_up else None,
        )

    def accept(self) -> None:
        try:
            self.value()
        except InvalidLinkError as error:
            self.error.setText(str(error))
            self.error.show()
            self.adjustSize()  # makes room for the explanation
            self.link.setFocus()
            return
        super().accept()

    def _update_controls(self) -> None:
        self.follow_up_on.setEnabled(self.has_follow_up.isChecked())
        self.save_button.setEnabled(bool(self.name.text().strip()))


def _is_other_choice(participant: Participant, status: Participation) -> bool:
    """Whether to offer a status that is neither the current one nor the usual next one."""
    following = _NEXT.get(participant.status, (None,))[0]
    return status not in (participant.status, following)


def _group(participant: Participant) -> str:
    if participant.status == Participation.NOT_INCLUDED:
        return "Not included"
    return "Waiting for an answer" if participant.is_waiting else "Answered"
