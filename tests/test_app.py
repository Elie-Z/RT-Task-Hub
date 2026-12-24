import os
import subprocess
import sys
from contextlib import closing
from pathlib import Path

from taskhub.database.connection import open_database

# Closes every window as soon as the message is open, the main window first.
_CLOSE_EVERYTHING = """
import sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMainWindow
from taskhub import app

def close_all():
    if QApplication.activeModalWidget():
        for window in sorted(
            QApplication.topLevelWidgets(), key=lambda w: not isinstance(w, QMainWindow)
        ):
            window.close()

create = app._create_window
def create_window(connection):
    window = create(connection)
    timer = QTimer(window)
    timer.timeout.connect(close_all)
    timer.start(100)
    return window

app._create_window = create_window
sys.exit(app.run())
"""


def test_closing_while_the_upgrade_message_is_open_ends_the_program(tmp_path):
    database = tmp_path / "taskhub.db"
    with closing(open_database(database)) as connection:
        connection.execute("INSERT INTO startup_notice (text) VALUES ('Something changed')")
    result = subprocess.run(
        [sys.executable, "-c", _CLOSE_EVERYTHING],
        env=os.environ | {"TASKHUB_DATA_DIR": str(tmp_path), "QT_QPA_PLATFORM": "offscreen"},
        cwd=Path(__file__).parent.parent,
        timeout=15,
    )
    assert result.returncode == 0
    with closing(open_database(database)) as connection:
        assert connection.execute("SELECT * FROM startup_notice").fetchall() == []
