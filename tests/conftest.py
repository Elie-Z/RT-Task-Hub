import os
import sys

import pytest

from taskhub.config import DATA_DIR_ENV_VAR

# Lets the interface tests run without showing windows or using the real mouse.
os.environ["QT_QPA_PLATFORM"] = "offscreen"


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "data folder" / "taskhub.db"


@pytest.fixture(autouse=True)
def separate_data_folder(monkeypatch, tmp_path):
    """Keeps every test away from the real data folder."""
    monkeypatch.setenv(DATA_DIR_ENV_VAR, str(tmp_path / "user data"))


@pytest.fixture(autouse=True)
def fail_on_errors_inside_qt(monkeypatch):
    """Qt reports errors in event handlers to sys.excepthook instead of raising."""
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *details: errors.append(details[1]))
    yield
    assert errors == []
