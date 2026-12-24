"""Keeping the installed program files in step with the latest GitHub release.

Each version lives in its own folder, and the newest complete one is used:

    RTEM Task Hub.exe        the launcher
    app/1.0.0/TaskHub.exe    the application

An update is downloaded, verified, unpacked and test-started in a separate
working folder. Renaming that folder to its version number is the last step, so
an update that fails or is interrupted leaves the working version untouched.
User data is stored elsewhere and is never changed here.

Only the standard library is used, because this is part of the small launcher.
"""

import hashlib
import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from taskhub import ORIGINAL_NAME, UPDATE_REPOSITORY

APP_EXE = "TaskHub.exe"
CHECKSUMS_FILE = "SHA256SUMS.txt"

# Set this to test updates against a local server instead of GitHub.
UPDATE_URL_ENV_VAR = "TASKHUB_UPDATE_URL"

_CHECK_TIMEOUT_SECONDS = 8
_DOWNLOAD_TIMEOUT_SECONDS = 30
_SELF_CHECK_TIMEOUT_SECONDS = 180
_WORK_FOLDER = "update.partial"

# Called with a message and, while downloading, the fraction done.
Report = Callable[[str, float | None], None]


class OfflineError(Exception):
    """GitHub could not be reached."""


class UpdateError(Exception):
    """The check or the update failed. The message is user-friendly."""


@dataclass(frozen=True)
class Release:
    version: str
    package_url: str
    checksums_url: str


def package_name(version: str) -> str:
    """The ZIP that installed launchers download. New users get the Setup file instead."""
    # Installed launchers expect this name, so it stays as it was in version 1.0.
    return f"RT-Task-Hub-{version}-portable.zip"


def parse_version(text: str) -> tuple[int, int, int] | None:
    """Read "v1.2.3" or "1.2.3", or return None if it is anything else."""
    parts = text.removeprefix("v").split(".")
    if len(parts) != 3 or not all(part.isascii() and part.isdigit() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def installed_versions(apps: Path) -> list[str]:
    """Return the complete versions in the `app` folder, newest first."""
    if not apps.is_dir():
        return []
    names = [
        folder.name
        for folder in apps.iterdir()
        if parse_version(folder.name) and (folder / APP_EXE).is_file()
    ]
    return sorted(names, key=parse_version, reverse=True)


def fetch_latest_release() -> Release:
    """Ask GitHub for the latest release. Its answer leaves out drafts and pre-releases."""
    url = os.environ.get(
        UPDATE_URL_ENV_VAR, f"https://api.github.com/repos/{UPDATE_REPOSITORY}/releases/latest"
    )
    try:
        with _open(url, _CHECK_TIMEOUT_SECONDS) as response:
            release = json.load(response)
    except urllib.error.HTTPError as error:
        raise UpdateError(f"The update service returned an error ({error.code}).") from error
    except ValueError as error:
        raise UpdateError("The update service sent an unreadable answer.") from error
    except OSError as error:
        raise OfflineError(str(error)) from error

    version = str(release.get("tag_name", "")).removeprefix("v")
    if release.get("prerelease") or release.get("draft") or not parse_version(version):
        raise UpdateError("The update service did not offer a stable version.")
    links = {asset["name"]: asset["browser_download_url"] for asset in release.get("assets", [])}
    try:
        return Release(version, links[package_name(version)], links[CHECKSUMS_FILE])
    except KeyError as error:
        raise UpdateError(f"Version {version} is missing {error}.") from error


def install_update(apps: Path, release: Release, report: Report) -> None:
    """Add a release to the `app` folder, or raise UpdateError and change nothing."""
    work = apps / _WORK_FOLDER
    try:
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        package = work / package_name(release.version)
        checksums = work / CHECKSUMS_FILE

        text = f"Downloading version {release.version}…"
        report(text, 0)
        _download(release.checksums_url, checksums, lambda fraction: None)
        _download(release.package_url, package, lambda fraction: report(text, fraction))

        report(f"Installing version {release.version}…", None)
        _verify(package, checksums)
        new_version = _unpack(package, release.version, work / "unpacked")

        report(f"Testing version {release.version}…", None)
        _self_check(new_version / APP_EXE)
        _move_into_place(new_version, apps / release.version)
    except (OSError, zipfile.BadZipFile, subprocess.SubprocessError) as error:
        raise UpdateError(str(error)) from error
    finally:
        shutil.rmtree(work, ignore_errors=True)


def remove_other_versions(apps: Path, keep: str) -> None:
    for version in installed_versions(apps):
        if version != keep:
            shutil.rmtree(apps / version, ignore_errors=True)


def _open(url: str, timeout: int):
    request = urllib.request.Request(url, headers={"User-Agent": "RT-Task-Hub-Launcher"})
    return urllib.request.urlopen(request, timeout=timeout)


def _download(url: str, target: Path, on_progress: Callable[[float], None]) -> None:
    with _open(url, _DOWNLOAD_TIMEOUT_SECONDS) as response, target.open("wb") as file:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        while chunk := response.read(256 * 1024):
            file.write(chunk)
            done += len(chunk)
            if total:
                on_progress(done / total)


def _verify(package: Path, checksums: Path) -> None:
    """Compare the package with its line in the checksum file ("<sha256>  <name>")."""
    with package.open("rb") as file:
        actual = hashlib.file_digest(file, "sha256").hexdigest()
    if f"{actual}  {package.name}" not in checksums.read_text("utf-8").splitlines():
        raise UpdateError("The downloaded update is damaged.")


def _unpack(package: Path, version: str, target: Path) -> Path:
    prefix = f"{ORIGINAL_NAME}/app/{version}/"
    with zipfile.ZipFile(package) as archive:
        # The ZIP also holds the launcher, which cannot replace itself while running.
        archive.extractall(
            target, [name for name in archive.namelist() if name.startswith(prefix)]
        )
    folder = target / prefix
    if not (folder / APP_EXE).is_file():
        raise UpdateError("The downloaded update is incomplete.")
    return folder


def _self_check(app: Path) -> None:
    """Have the new version start up with a copy of the user's data."""
    result = subprocess.run([app, "--self-check"], timeout=_SELF_CHECK_TIMEOUT_SECONDS)
    if result.returncode != 0:
        raise UpdateError("The new version did not start correctly on this computer.")


def _move_into_place(source: Path, target: Path) -> None:
    if target.exists():  # left behind without its program file, so it is not in use
        shutil.rmtree(target)
    for attempt in range(10):
        try:
            source.rename(target)
            return
        except PermissionError:  # antivirus programs briefly hold new files open
            if attempt == 9:
                raise
            time.sleep(0.5)
