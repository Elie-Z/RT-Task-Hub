from pathlib import Path

from taskhub.config import DATA_DIR_ENV_VAR, database_path


def test_data_is_stored_in_local_app_data(monkeypatch):
    monkeypatch.delenv(DATA_DIR_ENV_VAR, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\Someone\AppData\Local")

    assert database_path() == Path(r"C:\Users\Someone\AppData\Local\RT Task Hub\taskhub.db")


def test_data_directory_can_be_overridden(monkeypatch, tmp_path):
    monkeypatch.setenv(DATA_DIR_ENV_VAR, str(tmp_path))

    assert database_path() == tmp_path / "taskhub.db"
