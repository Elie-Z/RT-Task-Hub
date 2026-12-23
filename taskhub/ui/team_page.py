"""Team page: PTO requests and time corrections."""

from dataclasses import replace
from datetime import date

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QLabel,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from taskhub.core.models import TrackedWork
from taskhub.core.team import (
    CorrectionResult,
    Decision,
    PtoRequest,
    TeamMember,
    TimeCorrection,
)
from taskhub.database.team_repository import TeamRepository
from taskhub.ui.formatting import describe_overlaps, format_date, format_period, format_times
from taskhub.ui.members_dialog import MembersDialog
from taskhub.ui.record_table import RecordTable, record_panel
from taskhub.ui.team_dialogs import CorrectionDialog, PtoDialog
from taskhub.ui.theme import APRICOT, CORAL, MINT
from taskhub.ui.widgets import button

_DECISION_COLORS = {
    Decision.PENDING: APRICOT,
    Decision.APPROVED: MINT,
    Decision.DECLINED: CORAL,
}
_RESULT_COLORS = {
    CorrectionResult.TO_VALIDATE: APRICOT,
    CorrectionResult.VALIDATED: MINT,
    CorrectionResult.REJECTED: CORAL,
}


class TeamPage(QWidget):
    """Saves changes itself and reports them, so other pages can update."""

    changed = Signal()

    def __init__(self, team: TeamRepository, today: date) -> None:
        super().__init__()
        self._team = team
        self._today = today

        # PTO requests
        self.pto_table = RecordTable(
            ("RT", "Dates", "Type", "Decision", "Plotted", "Notes"), flexible=("RT", "Notes")
        )
        self.pto_table.open_requested.connect(self.open_pto)
        self.pto_table.itemSelectionChanged.connect(self._update_controls)
        self.pto_summary = QLabel(objectName="secondary")
        self.show_all_pto = QCheckBox("Show past and declined")
        self.show_all_pto.toggled.connect(self._show_records)
        self.add_pto_button = button("Add PTO request", "plus")
        self.add_pto_button.clicked.connect(self.add_pto)
        self.approve_button = button("Approve", "check")
        self.approve_button.clicked.connect(self._approve)
        self.decline_button = button("Decline", "x")
        self.decline_button.clicked.connect(lambda: self._decide(Decision.DECLINED))
        self.plot_button = button("Mark as plotted", "calendar")
        self.plot_button.clicked.connect(self._mark_plotted)
        members_button = button("RTs…", "users")
        members_button.clicked.connect(self.manage_members)
        pto_panel = record_panel(
            "PTO requests",
            self.pto_summary,
            (self.show_all_pto, members_button, self.add_pto_button),
            self.pto_table,
            (self.approve_button, self.decline_button, self.plot_button),
        )

        # Time corrections
        self.correction_table = RecordTable(
            ("RT", "Day", "Recorded", "Requested", "Result", "Reason"), flexible=("RT", "Reason")
        )
        self.correction_table.open_requested.connect(self.open_correction)
        self.correction_table.itemSelectionChanged.connect(self._update_controls)
        self.correction_summary = QLabel(objectName="secondary")
        self.show_all_corrections = QCheckBox("Show completed")
        self.show_all_corrections.toggled.connect(self._show_records)
        self.add_correction_button = button("Add time correction", "plus")
        self.add_correction_button.clicked.connect(self.add_correction)
        self.validate_button = button("Validate", "check")
        self.validate_button.clicked.connect(lambda: self._resolve(CorrectionResult.VALIDATED))
        self.reject_button = button("Reject", "x")
        self.reject_button.clicked.connect(lambda: self._resolve(CorrectionResult.REJECTED))
        correction_panel = record_panel(
            "Time corrections",
            self.correction_summary,
            (self.show_all_corrections, self.add_correction_button),
            self.correction_table,
            (self.validate_button, self.reject_button),
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 4, 24, 24)
        layout.setSpacing(14)
        layout.addWidget(pto_panel, stretch=1)
        layout.addWidget(correction_panel, stretch=1)

    def refresh(self, today: date) -> None:
        """Show what is currently stored."""
        self._today = today
        counts = self._team.count_open_work()
        self.pto_summary.setText(
            f"{counts[TrackedWork.PTO_REVIEW]} to review, "
            f"{counts[TrackedWork.PTO_PLOTTING]} to plot"
        )
        self.correction_summary.setText(f"{counts[TrackedWork.TIME_CORRECTIONS]} to validate")
        self._show_records()

    def _show_records(self) -> None:
        requests = [
            request
            for request in self._team.list_pto()
            if self.show_all_pto.isChecked() or request.is_current(self._today)
        ]
        self.pto_table.show_records(requests, [self._pto_cells(r) for r in requests])
        corrections = [
            correction
            for correction in self._team.list_corrections()
            if self.show_all_corrections.isChecked()
            or correction.result == CorrectionResult.TO_VALIDATE
        ]
        self.correction_table.show_records(
            corrections, [self._correction_cells(c) for c in corrections]
        )
        self._update_controls()

    def _pto_cells(self, request: PtoRequest) -> list[tuple[str, str | None]]:
        plotted = ("", None)
        if request.decision == Decision.APPROVED:
            plotted = ("Yes", MINT) if request.plotted else ("Not yet", APRICOT)
        return [
            (request.member.name, None),
            (format_period(request.first_day, request.last_day, self._today), None),
            (request.type.value, None),
            (request.decision.value, _DECISION_COLORS[request.decision]),
            plotted,
            (_one_line(request.notes), None),
        ]

    def _correction_cells(self, correction: TimeCorrection) -> list[tuple[str, str | None]]:
        return [
            (correction.member.name, None),
            (format_date(correction.day, self._today), None),
            (format_times(correction.recorded_start, correction.recorded_end), None),
            (format_times(correction.requested_start, correction.requested_end), None),
            (correction.result.value, _RESULT_COLORS[correction.result]),
            (_one_line(correction.reason), None),
        ]

    def _update_controls(self) -> None:
        request = self.pto_table.selected_record()
        self.approve_button.setEnabled(bool(request and request.decision != Decision.APPROVED))
        self.decline_button.setEnabled(bool(request and request.decision != Decision.DECLINED))
        self.plot_button.setEnabled(bool(request and request.needs_plotting))
        correction = self.correction_table.selected_record()
        self.validate_button.setEnabled(
            bool(correction and correction.result != CorrectionResult.VALIDATED)
        )
        self.reject_button.setEnabled(
            bool(correction and correction.result != CorrectionResult.REJECTED)
        )

    # RTs

    def manage_members(self) -> None:
        dialog = MembersDialog(self, self._team)
        dialog.exec()
        dialog.deleteLater()
        self.changed.emit()

    def _members_or_ask(self) -> list[TeamMember]:
        """Return the RTs, first asking the user to add some if there are none."""
        if not self._team.list_members():
            self.manage_members()
        return self._team.list_members()

    # PTO requests

    def add_pto(self) -> None:
        if members := self._members_or_ask():
            self._run_pto_dialog(PtoDialog(self, members, self._team.list_pto(), self._today))

    def open_pto(self, request: PtoRequest) -> None:
        self._run_pto_dialog(
            PtoDialog(
                self, self._team.list_members(), self._team.list_pto(), self._today, request
            )
        )

    def _run_pto_dialog(self, dialog: PtoDialog) -> None:
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        if dialog.delete_confirmed:
            self._team.delete_pto(dialog.value().id)
            self.changed.emit()
        elif accepted:
            self._team.save_pto(dialog.value())
            self.changed.emit()
        dialog.deleteLater()

    def _approve(self) -> None:
        request = self.pto_table.selected_record()
        overlaps = describe_overlaps(request, self._team.list_pto(), self._today)
        if overlaps:
            answer = QMessageBox.question(
                self,
                "Approve PTO",
                f"{overlaps}\n\nApprove anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self._decide(Decision.APPROVED)

    def _decide(self, decision: Decision) -> None:
        self._team.save_pto(replace(self.pto_table.selected_record(), decision=decision))
        self.changed.emit()

    def _mark_plotted(self) -> None:
        self._team.save_pto(replace(self.pto_table.selected_record(), plotted=True))
        self.changed.emit()

    # Time corrections

    def add_correction(self) -> None:
        if members := self._members_or_ask():
            self._run_correction_dialog(CorrectionDialog(self, members, self._today))

    def open_correction(self, correction: TimeCorrection) -> None:
        self._run_correction_dialog(
            CorrectionDialog(self, self._team.list_members(), self._today, correction)
        )

    def _run_correction_dialog(self, dialog: CorrectionDialog) -> None:
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        if dialog.delete_confirmed:
            self._team.delete_correction(dialog.value().id)
            self.changed.emit()
        elif accepted:
            self._team.save_correction(dialog.value())
            self.changed.emit()
        dialog.deleteLater()

    def _resolve(self, result: CorrectionResult) -> None:
        self._team.save_correction(
            replace(self.correction_table.selected_record(), result=result)
        )
        self.changed.emit()


def _one_line(text: str | None) -> str:
    return " ".join((text or "").split())
