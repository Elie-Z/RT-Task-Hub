"""Forms for PTO requests and time corrections."""

from datetime import date, time

from PySide6.QtCore import QTime
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QTimeEdit,
    QWidget,
)

from taskhub.core.team import (
    CorrectionResult,
    Decision,
    PtoRequest,
    PtoType,
    TeamMember,
    TimeCorrection,
)
from taskhub.ui.formatting import describe_overlaps
from taskhub.ui.record_dialog import RecordDialog, date_edit, enum_choice, notes_edit


class PtoDialog(RecordDialog):
    def __init__(
        self,
        parent: QWidget,
        members: list[TeamMember],
        all_requests: list[PtoRequest],
        today: date,
        request: PtoRequest | None = None,
    ) -> None:
        super().__init__(parent, "PTO request", is_new=request is None)
        self._id = request.id if request else None
        self._all_requests = all_requests
        self._today = today

        self.member = _member_choice(members, request.member if request else None)
        self.type = enum_choice(PtoType)
        self.first_day = date_edit(request.first_day if request else today)
        self.last_day = date_edit(request.last_day if request else today)
        self.decision = enum_choice(Decision)
        self.plotted = QCheckBox("Plotted in the official schedule")
        self.help = QLabel(objectName="secondary")
        self.help.setWordWrap(True)
        self.notes = notes_edit()
        if request:
            self.type.setCurrentText(request.type.value)
            self.decision.setCurrentText(request.decision.value)
            self.plotted.setChecked(request.plotted)
            self.notes.setPlainText(request.notes or "")

        self.form.addRow("&RT", self.member)
        self.form.addRow("&Type", self.type)
        self.form.addRow("&First day", self.first_day)
        self.form.addRow("&Last day", self.last_day)
        self.form.addRow("&Decision", self.decision)
        self.form.addRow("", self.plotted)
        self.form.addRow("", self.help)
        self.form.addRow("&Notes", self.notes)

        self.first_day.dateChanged.connect(self._on_first_day_change)
        self.last_day.dateChanged.connect(self._on_dates_change)
        self.decision.currentIndexChanged.connect(self._update_controls)
        self.member.currentIndexChanged.connect(self._update_controls)
        self._update_controls()

    def value(self) -> PtoRequest:
        return PtoRequest(
            member=_selected_member(self.member),
            first_day=self.first_day.date().toPython(),
            last_day=self.last_day.date().toPython(),
            type=PtoType(self.type.currentText()),
            decision=Decision(self.decision.currentText()),
            plotted=self.plotted.isEnabled() and self.plotted.isChecked(),
            notes=self.notes.toPlainText().strip() or None,
            id=self._id,
        )

    def _on_first_day_change(self) -> None:
        if self.last_day.date() < self.first_day.date():
            self.last_day.setDate(self.first_day.date())
        self._on_dates_change()

    def _on_dates_change(self) -> None:
        # The schedule still has the old dates, so it has to be plotted again.
        self.plotted.setChecked(False)
        self._update_controls()

    def _update_controls(self) -> None:
        self.plotted.setEnabled(self.decision.currentText() == Decision.APPROVED)
        request = self.value()
        valid = request.last_day >= request.first_day
        self.save_button.setEnabled(valid)
        if valid:
            self.help.setText(describe_overlaps(request, self._all_requests, self._today))
        else:
            self.help.setText("The last day must not be before the first day.")


class CorrectionDialog(RecordDialog):
    def __init__(
        self,
        parent: QWidget,
        members: list[TeamMember],
        today: date,
        correction: TimeCorrection | None = None,
    ) -> None:
        super().__init__(parent, "time correction", is_new=correction is None)
        self._id = correction.id if correction else None

        self.member = _member_choice(members, correction.member if correction else None)
        self.day = date_edit(correction.day if correction else today)
        self.has_recorded_start = QCheckBox("In")
        self.has_recorded_end = QCheckBox("Out")
        self.recorded_start = _time_edit(time(9))
        self.recorded_end = _time_edit(time(17))
        self.requested_start = _time_edit(time(9))
        self.requested_end = _time_edit(time(17))
        self.result = enum_choice(CorrectionResult)
        self.reason = notes_edit()

        self.has_recorded_start.setChecked(True)
        self.has_recorded_end.setChecked(True)
        if correction:
            self._load(correction)
        for box, field in (
            (self.has_recorded_start, self.recorded_start),
            (self.has_recorded_end, self.recorded_end),
        ):
            field.setEnabled(box.isChecked())
            box.toggled.connect(field.setEnabled)

        recorded = QHBoxLayout()
        recorded.addWidget(self.has_recorded_start)
        recorded.addWidget(self.recorded_start, stretch=1)
        recorded.addSpacing(12)
        recorded.addWidget(self.has_recorded_end)
        recorded.addWidget(self.recorded_end, stretch=1)
        requested = QHBoxLayout()
        requested.setSpacing(8)
        requested.addWidget(QLabel("In"))
        requested.addWidget(self.requested_start, stretch=1)
        requested.addSpacing(12)
        requested.addWidget(QLabel("Out"))
        requested.addWidget(self.requested_end, stretch=1)

        self.form.addRow("&RT", self.member)
        self.form.addRow("&Day", self.day)
        self.form.addRow("Recorded", recorded)
        self.form.addRow("", QLabel("Untick In or Out if it was not recorded.", objectName="secondary"))
        self.form.addRow("Requested", requested)
        self.form.addRow("Res&ult", self.result)
        self.form.addRow("R&eason", self.reason)

    def value(self) -> TimeCorrection:
        return TimeCorrection(
            member=_selected_member(self.member),
            day=self.day.date().toPython(),
            recorded_start=(
                _time_of(self.recorded_start) if self.has_recorded_start.isChecked() else None
            ),
            recorded_end=(
                _time_of(self.recorded_end) if self.has_recorded_end.isChecked() else None
            ),
            requested_start=_time_of(self.requested_start),
            requested_end=_time_of(self.requested_end),
            result=CorrectionResult(self.result.currentText()),
            reason=self.reason.toPlainText().strip() or None,
            id=self._id,
        )

    def _load(self, correction: TimeCorrection) -> None:
        self.has_recorded_start.setChecked(correction.recorded_start is not None)
        self.has_recorded_end.setChecked(correction.recorded_end is not None)
        for field, value in (
            (self.recorded_start, correction.recorded_start),
            (self.recorded_end, correction.recorded_end),
            (self.requested_start, correction.requested_start),
            (self.requested_end, correction.requested_end),
        ):
            if value is not None:
                field.setTime(QTime(value.hour, value.minute))
        self.result.setCurrentText(correction.result.value)
        self.reason.setPlainText(correction.reason or "")


def _member_choice(members: list[TeamMember], selected: TeamMember | None) -> QComboBox:
    combo = QComboBox()
    # Someone who has left the team still belongs on their own records.
    if selected and selected not in members:
        members = [selected, *members]
    for member in members:
        combo.addItem(member.name, member.id)
    if selected:
        combo.setCurrentIndex(combo.findData(selected.id))
    return combo


def _selected_member(combo: QComboBox) -> TeamMember:
    return TeamMember(combo.currentData(), combo.currentText())


def _time_edit(value: time) -> QTimeEdit:
    field = QTimeEdit(QTime(value.hour, value.minute))
    field.setDisplayFormat("HH:mm")
    return field


def _time_of(field: QTimeEdit) -> time:
    return time(field.time().hour(), field.time().minute())
