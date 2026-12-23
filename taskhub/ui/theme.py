"""Colours and shared styling."""

STYLESHEET = """
QMainWindow, QDialog { background: #F3F5F7; }
QWidget { color: #1F2A37; font-family: "Segoe UI"; font-size: 10pt; }
QLabel { background: transparent; }

#header { background: #FFFFFF; border-bottom: 1px solid #DCE1E7; }
#appName { font-size: 13pt; font-weight: 600; }
#pageButton {
    border: none; border-bottom: 3px solid transparent; border-radius: 0;
    background: transparent; padding: 14px 12px 11px 12px;
}
#pageButton:hover { color: #0F6B65; }
#pageButton:checked { border-bottom-color: #0F766E; color: #0F6B65; font-weight: 600; }
#pageButton:focus { background: #E6F2F1; }

QPushButton {
    background: #FFFFFF; border: 1px solid #C3CBD5; border-radius: 6px; padding: 7px 14px;
}
QPushButton:hover { background: #EEF1F4; }
QPushButton:focus { border-color: #0F766E; }
QPushButton:disabled { background: #EEF1F4; color: #66717F; }
QPushButton#primary {
    background: #0F766E; border-color: #0F766E; color: #FFFFFF; font-weight: 600;
}
QPushButton#primary:hover { background: #0B5F59; }
QPushButton#primary:focus { border: 2px solid #073F3B; padding: 6px 13px; }
QPushButton#primary:disabled { background: #D5DBE1; border-color: #D5DBE1; color: #66717F; }
QPushButton#danger { color: #B42318; }

#panel { background: #FFFFFF; border: 1px solid #DCE1E7; border-radius: 10px; }
#column { background: #E6EAEE; border: 2px solid #E6EAEE; border-radius: 10px; }
#column[dropTarget="true"] { border-color: #0F766E; background: #DCEBEA; }
#columnTitle, #sectionTitle { font-size: 11pt; font-weight: 600; }
#secondary { color: #566273; }
#figure { font-size: 26pt; font-weight: 600; }
#figure[alert="true"] { color: #B42318; }

#arrow { padding: 7px 11px; font-weight: 600; }
#day { background: #F3F5F7; border: 1px solid #E3E8ED; border-radius: 8px; }
#day[today="true"] { background: #EAF4F3; border-color: #0F766E; }
#dayName { font-weight: 600; }
#addOnDay { border: none; border-radius: 4px; background: transparent; padding: 0 5px; }
#addOnDay:hover, #addOnDay:focus { background: #D5E7E5; }
#item { background: #FFFFFF; border: 1px solid #D3D9E0; border-left: 4px solid #566273; }
#item[kind="event"] { border-left-color: #0F766E; }
#item[kind="external"] { border-left-color: #4F5FB8; }
#item[kind="pto"] { border-left-color: #B7791F; }
#item[kind="overdue"] { border-left-color: #B42318; }
#item:hover, #item:focus { background: #E9EEF2; }
#itemTitle { font-size: 9pt; }
#itemDetail { color: #566273; font-size: 8pt; }
#reminders { background: #FBEFD5; border-bottom: 1px solid #E8D3A2; }

#card { background: #FFFFFF; border: 1px solid #D3D9E0; border-radius: 8px; }
#card:hover { border-color: #8CA3A1; }
#card:focus { border-color: #0F766E; }
#cardTitle { font-weight: 600; }
#cardDetail { color: #566273; font-size: 9pt; }
#openWork { color: #8A4B00; font-size: 9pt; font-weight: 600; }
#cardDetail[overdue="true"] { color: #B42318; font-weight: 600; }
#priority { font-size: 9pt; font-weight: 600; border-radius: 4px; padding: 1px 6px; }
#priority[level="High"] { background: #FBE4E1; color: #9B1C12; }
#priority[level="Medium"] { background: #FBEFD5; color: #7A4B00; }
#priority[level="Low"] { background: #E3EAF1; color: #3B4A5C; }

QTableWidget { background: #FFFFFF; border: 1px solid #E3E8ED; outline: none; }
QTableWidget::item { border-bottom: 1px solid #EEF1F4; padding: 0 6px; }
QTableWidget::item:selected { background: #DCEBEA; color: #1F2A37; }
QHeaderView::section {
    background: #F3F5F7; color: #566273; border: none; border-bottom: 1px solid #DCE1E7;
    padding: 6px;
}

QProgressBar {
    background: #E3E8ED; border: none; border-radius: 5px; min-height: 10px; max-height: 10px;
}
QProgressBar::chunk { background: #0F766E; border-radius: 5px; }
QScrollArea, #scrollContent { background: transparent; border: none; }
"""
