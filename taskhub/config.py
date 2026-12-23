"""Where the application keeps its data."""

import os
from pathlib import Path

from taskhub import ORIGINAL_NAME

DATABASE_FILENAME = "taskhub.db"

# Set this to use a separate data folder, e.g. during development or testing.
DATA_DIR_ENV_VAR = "TASKHUB_DATA_DIR"


def data_directory() -> Path:
    """Return the per-user data folder, which is never the installation folder.

    Local (not Roaming) AppData is used because syncing a live SQLite file
    between machines can corrupt it.
    """
    override = os.environ.get(DATA_DIR_ENV_VAR)
    if override:
        return Path(override)

    local_app_data = os.environ.get("LOCALAPPDATA")
    base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
    return base / ORIGINAL_NAME


def database_path() -> Path:
    return data_directory() / DATABASE_FILENAME


def logo_path() -> Path:
    """Return where a company logo can be placed, to be shown in the window.

    It is kept with the user's data because the logo belongs to the company: it is
    not part of the application or its public repository.
    """
    return data_directory() / "logo.png"
