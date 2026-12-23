import hashlib
import json
import os
import subprocess
import sys
import threading
import zipfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import launcher
from taskhub import single_instance, updater
from taskhub.config import DATA_DIR_ENV_VAR


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture
def server(tmp_path, monkeypatch):
    """A local stand-in for GitHub. Returns the folder it serves and its address."""
    folder = tmp_path / "server"
    folder.mkdir()
    http = ThreadingHTTPServer(("127.0.0.1", 0), partial(_QuietHandler, directory=folder))
    threading.Thread(target=http.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{http.server_port}"
    monkeypatch.setenv(updater.UPDATE_URL_ENV_VAR, f"{address}/latest.json")
    yield folder, address
    http.shutdown()
    http.server_close()


@pytest.fixture
def apps(tmp_path):
    folder = tmp_path / "installed" / "app"
    add_version(folder, "1.0.0")
    return folder


@pytest.fixture
def self_check(monkeypatch):
    """Replaces starting the new version. Set `returncode` to choose the outcome."""
    outcome = subprocess.CompletedProcess([], returncode=0)
    monkeypatch.setattr(updater.subprocess, "run", lambda *args, **options: outcome)
    return outcome


@pytest.fixture
def started(monkeypatch):
    """Replaces starting the application, and lists what was started."""
    paths = []
    monkeypatch.setattr(launcher, "_start", lambda path: paths.append(path) or True)
    monkeypatch.setattr(launcher, "_READING_SECONDS", 0)
    return paths


def add_version(apps, version):
    (apps / version).mkdir(parents=True)
    (apps / version / updater.APP_EXE).write_text(version)


def publish(server, version, checksum=None, files=None, **details):
    folder, address = server
    name = updater.package_name(version)
    with zipfile.ZipFile(folder / name, "w") as archive:
        archive.writestr("RT Task Hub/RTEM Task Hub.exe", "launcher")
        for file in files if files is not None else [updater.APP_EXE, "_internal/library.dll"]:
            archive.writestr(f"RT Task Hub/app/{version}/{file}", version)
    checksum = checksum or hashlib.sha256((folder / name).read_bytes()).hexdigest()
    (folder / updater.CHECKSUMS_FILE).write_text(f"{'0' * 64}  Setup.exe\n{checksum}  {name}\n")
    assets = [
        {"name": n, "browser_download_url": f"{address}/{n}"}
        for n in (name, updater.CHECKSUMS_FILE)
    ]
    release = {"tag_name": f"v{version}", "assets": assets, "prerelease": False, **details}
    (folder / "latest.json").write_text(json.dumps(release))


def launch(apps):
    messages = []
    problem = launcher.update_and_start(apps, lambda text, fraction: messages.append(text))
    return problem, messages


def contents(folder):
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*"))


@pytest.mark.parametrize("text", ["", "1.0", "1.0.0-beta", "v1.0.x", "1.0.0.0", "1.-1.0"])
def test_only_plain_versions_are_accepted(text):
    assert updater.parse_version(text) is None


def test_versions_are_compared_as_numbers_and_incomplete_ones_ignored(tmp_path):
    for version in ("1.9.0", "1.10.0"):
        add_version(tmp_path, version)
    (tmp_path / "2.0.0").mkdir()
    (tmp_path / updater._WORK_FOLDER).mkdir()
    assert updater.installed_versions(tmp_path) == ["1.10.0", "1.9.0"]


def test_update_is_installed_started_and_replaces_the_old_version(
    server, apps, self_check, started
):
    publish(server, "1.1.0")
    problem, messages = launch(apps)
    assert problem is None
    assert started == [apps / "1.1.0" / updater.APP_EXE]
    assert contents(apps) == [
        "1.1.0",
        f"1.1.0/{updater.APP_EXE}",
        "1.1.0/_internal",
        "1.1.0/_internal/library.dll",
    ]
    assert messages[1] == "Version 1.1.0 is available."
    assert "Downloading version 1.1.0…" in messages
    assert messages[-1] == "Updated to version 1.1.0. Starting…"


@pytest.mark.parametrize("version", ["1.0.0", "0.9.9"])
def test_same_or_older_release_changes_nothing(server, apps, started, version):
    publish(server, version)
    problem, messages = launch(apps)
    assert problem is None
    assert messages[-1] == "Version 1.0.0 is up to date. Starting…"
    assert contents(apps) == ["1.0.0", f"1.0.0/{updater.APP_EXE}"]
    assert started == [apps / "1.0.0" / updater.APP_EXE]


@pytest.mark.parametrize(
    "release",
    [
        {"checksum": "0" * 64},
        {"files": ["readme.txt"]},
        {"prerelease": True},
        {"draft": True},
        {"assets": []},
        {"tag_name": "v1.1.0-beta"},
    ],
)
def test_unusable_release_keeps_the_working_version(server, apps, self_check, started, release):
    publish(server, "1.1.0", **release)
    problem, _ = launch(apps)
    assert "version 1.0.0 was started instead" in problem
    assert started == [apps / "1.0.0" / updater.APP_EXE]
    assert contents(apps) == ["1.0.0", f"1.0.0/{updater.APP_EXE}"]


def test_version_that_fails_its_self_check_is_not_installed(server, apps, self_check, started):
    publish(server, "1.1.0")
    self_check.returncode = 1
    problem, _ = launch(apps)
    assert "did not start correctly" in problem
    assert started == [apps / "1.0.0" / updater.APP_EXE]
    assert contents(apps) == ["1.0.0", f"1.0.0/{updater.APP_EXE}"]


def test_download_that_breaks_off_keeps_the_working_version(server, apps, self_check, started):
    publish(server, "1.1.0")
    (server[0] / updater.package_name("1.1.0")).unlink()
    problem, _ = launch(apps)
    assert "404" in problem
    assert contents(apps) == ["1.0.0", f"1.0.0/{updater.APP_EXE}"]


def test_service_errors_and_nonsense_keep_the_working_version(server, apps, started):
    assert "404" in launch(apps)[0]
    (server[0] / "latest.json").write_text("<html>")
    assert "unreadable" in launch(apps)[0]
    assert len(started) == 2


def test_offline_starts_the_installed_version(apps, started, monkeypatch):
    monkeypatch.setenv(updater.UPDATE_URL_ENV_VAR, "http://127.0.0.1:9/latest.json")
    problem, messages = launch(apps)
    assert problem is None
    assert messages[-1] == "No internet connection. Starting version 1.0.0…"
    assert started == [apps / "1.0.0" / updater.APP_EXE]


def test_old_version_is_kept_if_the_new_one_does_not_start(server, apps, self_check, monkeypatch):
    publish(server, "1.1.0")
    monkeypatch.setattr(launcher, "_start", lambda path: False)
    monkeypatch.setattr(launcher, "_READING_SECONDS", 0)
    assert "did not start" in launch(apps)[0]
    assert updater.installed_versions(apps) == ["1.1.0", "1.0.0"]


def test_missing_program_files_are_explained(tmp_path):
    assert "install RTEM Task Hub again" in launch(tmp_path)[0]


def test_lock_is_exclusive_and_depends_on_the_data_folder(tmp_path, monkeypatch):
    monkeypatch.setenv(DATA_DIR_ENV_VAR, str(tmp_path / "one"))
    lock = single_instance.app_lock()
    assert not single_instance.is_held(lock)
    assert single_instance.acquire(lock)
    assert single_instance.is_held(lock)
    assert not single_instance.acquire(lock)
    monkeypatch.setenv(DATA_DIR_ENV_VAR, str(tmp_path / "two"))
    assert not single_instance.is_held(single_instance.app_lock())


@pytest.mark.parametrize("content", [None, b"not a database" * 100])
def test_self_check_reports_problems_without_touching_the_database(
    tmp_path, content
):
    database = tmp_path / "taskhub.db"
    if content:
        database.write_bytes(content)
    environment = {DATA_DIR_ENV_VAR: str(tmp_path)}
    result = subprocess.run(
        [sys.executable, "main.py", "--self-check"],
        cwd=Path(__file__).parent.parent,
        env={**os.environ, **environment},
        timeout=60,
    )
    assert result.returncode == (1 if content else 0)
    assert (database.read_bytes() if database.exists() else None) == content
    assert (tmp_path / "self-check.log").exists() == bool(content)
